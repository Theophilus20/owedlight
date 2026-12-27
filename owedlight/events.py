"""Pairing a device, and accepting only what that device signed."""

import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import time

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I
CODE_LIFE = 10 * 60
TRIES = 8          # wrong codes from one address in ten minutes
ALL_TRIES = 1000   # and from everywhere. A code is one of a million million
KINDS = ("start", "on", "off", "beat", "gap")
ANSWERS = {0: ("cut", "unplugged"), 1: ("grid", "generator")}
MAX_AGE = 45 * 86400


class Refused(Exception):
    """The request is not accepted. The message is safe to show."""
    status = 403


class Unreadable(Refused):
    """One report is wrong in itself. The device leaves it out and carries on, and those hours count as unknown."""
    status = 400


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def new_code(store, name, now=None):
    now = int(now or time.time())
    code = "".join(secrets.choice(ALPHABET) for _ in range(8))
    name = re.sub(r"\s+", " ", name).strip()[:40] or "Phone"
    with store.write() as db:
        db.execute("delete from pair_codes where expires < ? or used = 1", (now,))
        db.execute("insert into pair_codes (code_hash, name, expires) values (?, ?, ?)",
                   (_digest(code), name, now + CODE_LIFE))
    return code[:4] + "-" + code[4:]


def _clean(code):
    return re.sub(r"[^A-Z0-9]", "", str(code).upper())


def waiting_code(store, code, now=None):
    """The device name and end time of a code nobody has typed yet, or None."""
    return store.one("select name, expires from pair_codes where code_hash = ? and used = 0 and expires >= ?",
                     _digest(_clean(code)), int(now or time.time()))


def _from(address):
    """Wrong codes are counted for each address, so a stranger cannot use up the owner's tries. IPv6 homes have a whole /64."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return "pair"
    return "pair " + _digest(str(ip if ip.version == 4 else ipaddress.ip_network((ip, 64), strict=False)))[:16]


def pair(store, code, now=None, address=""):
    """Swap a short code for a device id and its secret. Each code works once."""
    now = int(now or time.time())
    clean, who = _clean(code), _from(address)
    with store.write() as db:
        db.execute("delete from attempts where at < ?", (now - CODE_LIFE,))
        mine, everyone = db.execute("select coalesce(sum(what = ?), 0), count(*) from attempts where what like 'pair%'", (who,)).fetchone()
        if mine >= TRIES or everyone >= ALL_TRIES:
            blocked = True
            row = None
        else:
            blocked = False
            row = db.execute("select * from pair_codes where code_hash = ? and used = 0 and expires >= ?",
                             (_digest(clean), now)).fetchone()
            if row is None:
                db.execute("insert into attempts values (?, ?)", (who, now))
            else:
                db.execute("update pair_codes set used = 1 where code_hash = ?", (row["code_hash"],))
                device = {"id": secrets.token_hex(6), "name": row["name"], "secret": secrets.token_hex(32)}
                db.execute("insert into devices (id, name, secret, created) values (?, ?, ?, ?)",
                           (device["id"], device["name"], device["secret"], now))
    if blocked:
        raise Refused("Too many wrong codes. Wait ten minutes and make a new one.")
    if row is None:
        raise Refused("That code is wrong or has expired. Make a new one on the Settings page.")
    return device


def signature(secret, raw):
    return hmac.new(bytes.fromhex(secret), raw, hashlib.sha256).hexdigest()


def _check(store, device_id, raw, sign):
    device = store.one("select * from devices where id = ? and removed is null", str(device_id))
    if device is None:
        raise Refused("This device is not paired.")
    if not hmac.compare_digest(signature(device["secret"], raw).encode(), str(sign).lower().encode()):
        raise Refused("The signature does not match this device.")
    try:
        message = json.loads(raw)
    except (ValueError, RecursionError):  # the second is thousands of brackets inside each other
        raise Refused("The message could not be read.") from None
    if not isinstance(message, dict) or message.get("device") != device["id"]:
        raise Refused("The message names another device.")
    return device, message


def _whole(value, low, high, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise Unreadable(f"Bad {name}.")
    return int(value)


def accept(store, device_id, raw, sign, now=None):
    """Save a signed batch of events. Sending the same batch twice changes nothing."""
    received = float(now or time.time())
    device, message = _check(store, device_id, raw, sign)
    batch = message.get("events")
    if not isinstance(batch, list) or not 0 < len(batch) <= 500:
        raise Unreadable("Send between 1 and 500 events.")
    sent = _whole(message.get("sent"), 1, 4e12, "send time") / 1000
    # A phone clock can be wrong. The same error applies to every event in the batch.
    drift = received - sent
    saved = 0
    with store.write() as db:
        for item in batch:
            if not isinstance(item, dict) or item.get("kind") not in KINDS:
                raise Unreadable("Unknown kind of event.")
            seq = _whole(item.get("seq"), 1, 1e9, "number")
            power = _whole(item.get("power"), 0, 1, "power")
            on_device = _whole(item.get("at"), 1, 4e12, "time") / 1000
            if on_device > sent + 10:
                raise Unreadable("An event cannot happen after it was sent.")
            on_device = min(on_device, sent)  # phones often set their clock back by a second or two
            if sent - on_device > MAX_AGE:
                raise Unreadable("That event is too old.")
            gap = None
            if item["kind"] == "gap":
                gap_device = _whole(item.get("gap_from"), 1, 4e12, "gap") / 1000
                if gap_device > on_device:
                    raise Unreadable("A gap cannot end before it starts.")
                gap = round(gap_device + drift)
            level = item.get("level")
            level = _whole(level, 0, 100, "battery level") if level is not None else None
            done = db.execute(
                "insert or ignore into events (device, seq, kind, power, at, at_device, received, gap_from, level)"
                " values (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (device["id"], seq, item["kind"], power, round(on_device + drift), int(on_device),
                 int(received), gap, level))
            saved += done.rowcount
        if message.get("sense") == "net":  # it watches the Wi-Fi, because its browser hides the charger
            db.execute("insert or ignore into settings values (?, '1')", ("net." + device["id"],))
        last = db.execute("select max(seq) from events where device = ?", (device["id"],)).fetchone()[0]
    return {"saved": saved, "last": last, "time": int(received * 1000)}


def answer(store, event_id, choice, device=None, now=None):
    """Record what the owner says about an event. Earlier answers stay in the table."""
    row = store.one("select * from events where id = ?", int(event_id))
    if row is None or (device and row["device"] != device):
        raise Refused("There is no such event.")
    if choice not in ANSWERS[row["power"]]:
        raise Refused("That answer does not fit this event.")
    store.db.execute("insert into answers (event_id, answer, at) values (?, ?, ?)",
                     (row["id"], choice, int(now or time.time())))


def signed_answer(store, device_id, raw, sign, now=None):
    device, message = _check(store, device_id, raw, sign)
    row = store.one("select id from events where device = ? and seq = ?", device["id"],
                    _whole(message.get("seq"), 1, 1e9, "number"))
    if row is None:
        raise Refused("There is no such event.")
    answer(store, row["id"], message.get("answer"), device["id"], now)


def leave(store, device_id, raw, sign, now=None):
    """A device disconnects itself. What it has sent stays in the record."""
    device, message = _check(store, device_id, raw, sign)
    if message.get("leave") is not True:
        raise Refused("The message could not be read.")
    remove_device(store, device["id"], now)


def remove_device(store, device_id, now=None):
    store.db.execute("update devices set removed = ? where id = ? and removed is null",
                     (int(now or time.time()), device_id))
