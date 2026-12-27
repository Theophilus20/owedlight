"""Watches a laptop's charger instead of a phone's. Needs only Python 3.9 or later.

    python watch.py https://door--owedlight-home--default--YOUR-ORG.sprites.app
"""

import argparse
import ctypes
import hashlib
import hmac
import http.client
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

FILE = Path.home() / ".owedlight-laptop.json"
LOOK, ASLEEP, SETTLE, SET_BACK, BEAT_MINUTE = 2, 90, 4, 10, 58
BROKEN = (OSError, ValueError, http.client.HTTPException)  # no connection, or an answer cut off in the middle


def plugged_in():
    """1 on mains, 0 on battery, None if this computer cannot tell."""
    if sys.platform == "win32":
        class Status(ctypes.Structure):
            _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte),
                        ("system", ctypes.c_ubyte), ("life", ctypes.c_ulong), ("full", ctypes.c_ulong)]
        s = Status()
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)) or s.ac > 1:
            return None
        return int(s.ac)
    if sys.platform == "darwin":
        out = subprocess.run(["pmset", "-g", "ps"], capture_output=True, text=True).stdout
        return 1 if "AC Power" in out else 0 if "Battery Power" in out else None
    for p in Path("/sys/class/power_supply").glob("*/online"):
        if (p.parent / "type").read_text().strip() == "Mains":
            return int(p.read_text())
    return None


def stay_awake():
    """Ask Windows not to sleep while this runs. The screen may still switch off."""
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)


class Watcher:
    def __init__(self, url, file=FILE, power=plugged_in, now=time.time, say=print):
        self.url, self.file, self.power_now, self.now, self.say = url.rstrip("/"), Path(file), power, now, say
        self.me = {"seq": 0, "queue": [], "last": 0, "power": None, "beat": ""}
        if self.file.exists():
            self.me.update(json.loads(self.file.read_text()))
        self.changed_at, self.retry_at, self.wait, self.refused = None, 0, 10, False

    def save(self):
        part = self.file.with_suffix(".part")
        part.unlink(missing_ok=True)
        part.touch(mode=0o600)  # it holds the laptop's key, so nobody else on this computer may read it
        part.write_text(json.dumps(self.me))
        part.replace(self.file)

    def post(self, path, value, signed=True):
        raw = json.dumps(value).encode()
        head = {"Content-Type": "application/json"}
        if signed:
            head.update({"X-Device": self.me["id"],
                         "X-Sign": hmac.new(bytes.fromhex(self.me["secret"]), raw, hashlib.sha256).hexdigest()})
        with urllib.request.urlopen(urllib.request.Request(self.url + path, raw, head), timeout=25) as r:
            return json.loads(r.read())

    def pair(self, code):
        got = self.post("/pair", {"code": code}, signed=False)
        self.me.update(id=got["id"], secret=got["secret"], url=self.url, seq=0, queue=[], last=0, power=None)
        self.save()

    def leave(self):
        """Disconnect this laptop. What it has sent stays in the record."""
        if self.me["power"] is not None and self.now() - self.me["last"] <= ASLEEP:
            self.add("beat", self.now())
        while self.me["queue"]:
            left, self.retry_at = len(self.me["queue"]), 0
            self.send()
            if len(self.me["queue"]) == left:
                break
        try:
            if self.me["queue"] and not self.refused:
                return False
            self.post("/leave", {"device": self.me["id"], "leave": True})
        except urllib.error.HTTPError as e:
            if e.code != 403:  # 403: it was already disconnected in Settings
                return False
        except BROKEN:
            return False
        self.file.unlink(missing_ok=True)
        return True

    def add(self, kind, at, **more):
        self.me["seq"] += 1
        self.me["queue"].append({"seq": self.me["seq"], "kind": kind, "power": self.me["power"],
                                 "at": int(at * 1000), **more})

    def look(self):
        """One look at the charger. Returns True if something was written down."""
        now, power, before = self.now(), self.power_now(), self.me["seq"]
        if power is None:
            return False
        if self.me["power"] is None:
            self.me["power"] = power
            self.add("start", now)
        elif self.me["last"] - now > SET_BACK:
            # The clock was moved back. What is waiting was timed by the old clock, so it moves back by as much.
            # Nobody can say how long this was away, so one number is left out: that stretch counts as unknown.
            by = int((self.me["last"] - now) * 1000)
            for e in self.me["queue"]:
                e["at"] -= by
                if "gap_from" in e:
                    e["gap_from"] -= by
            self.me["power"], self.changed_at, self.retry_at = power, None, 0
            self.me["seq"] += 1
            self.add("start", now)
        elif now - self.me["last"] > ASLEEP:
            self.me["power"], self.changed_at = power, None
            self.add("gap", now, gap_from=int(self.me["last"] * 1000))
        elif power != self.me["power"]:
            if self.changed_at is None:
                self.changed_at = now
            elif now - self.changed_at >= SETTLE:
                self.me["power"] = power
                self.add("on" if power else "off", self.changed_at)
                self.say(time.strftime("%H:%M:%S", time.localtime(self.changed_at)),
                         "the power is back" if power else "the power went")
                self.changed_at = None
        else:
            self.changed_at = None
        stamp = time.strftime("%Y-%m-%d %H", time.localtime(now))
        if time.localtime(now).tm_min >= BEAT_MINUTE and self.me["beat"] != stamp:
            self.me["beat"] = stamp
            self.add("beat", now)
        noted = self.me["seq"] != before
        # Write often enough to know when it stopped, without wearing the disk.
        if noted or now - self.me["last"] >= 20 or not self.me["last"]:
            self.me["last"] = now
            self.save()
        return noted

    def send(self):
        if not self.me["queue"] or self.now() < self.retry_at:
            return
        size, self.refused = 200, False
        while self.me["queue"]:
            batch = self.me["queue"][:size]
            try:
                self.post("/event", {"device": self.me["id"], "sent": int(self.now() * 1000), "events": batch})
            except urllib.error.HTTPError as e:
                if e.code == 400:  # one of them is wrong in itself. Find it and leave it out, so the rest can go
                    size = (len(batch) + 1) // 2
                    if len(batch) == 1:
                        self.me["queue"].pop(0)
                        self.save()
                    continue
                self.refused = e.code == 403
                self.say(f"The Sprite refused the message ({e.code}): {e.read(300).decode(errors='replace')}")
                break
            except BROKEN:
                self.say(f"No connection. {len(self.me['queue'])} waiting.")
                break
            self.me["queue"] = self.me["queue"][len(batch):]
            size, self.wait = min(200, size * 2), 10
            self.save()
        else:
            return
        self.retry_at = self.now() + self.wait
        self.wait = min(self.wait * 2, 120)


def main():
    ask = argparse.ArgumentParser(description="Watch this laptop's charger for Owedlight.")
    ask.add_argument("url", nargs="?", help="the public address of your home Sprite")
    ask.add_argument("--new", action="store_true", help="connect again with a new code")
    ask.add_argument("--leave", action="store_true", help="disconnect this laptop")
    args = ask.parse_args()
    if plugged_in() is None:
        sys.exit("This computer cannot tell whether it is plugged in.")
    url = args.url or (json.loads(FILE.read_text()).get("url") if FILE.exists() else None)
    if not url or not re.match(r"https://|http://(localhost|127\.0\.0\.1)[:/]", url):
        sys.exit("Give the https address of your Sprite's door.")
    w = Watcher(url)
    if args.leave:
        if not w.me.get("id"):
            sys.exit("This laptop is not connected.")
        sys.exit(0 if w.leave() else "No connection, so this laptop is still connected. Try again later.")
    if args.new or not w.me.get("id"):
        code = input("Type the code from the Settings page: ")
        try:
            w.pair(code)
        except urllib.error.HTTPError as e:
            sys.exit(json.loads(e.read())["error"])
    stay_awake()
    print("Watching. Keep this window open and the laptop plugged in. Press Ctrl+C to stop.")
    try:
        while True:
            w.look()
            w.send()
            time.sleep(LOOK)
    except KeyboardInterrupt:
        w.save()
        print("Stopped. Hours from now on will count as unknown.")


if __name__ == "__main__":
    main()
