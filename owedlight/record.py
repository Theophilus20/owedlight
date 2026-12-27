"""Turn events into hours. Four answers are possible for any second of the day:

light    a device in the house had mains power
dark     the power was out, and the owner or a second device confirmed it
unsure   one device lost its charger and nobody has said why yet
unknown  nothing was watching

Only "dark" is ever counted against the power company.
"""

import hashlib
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

STATES = ("light", "dark", "unsure", "unknown")
LETTER = {"light": "L", "dark": "D", "unsure": "U", "unknown": "?"}
GIVE_UP = 48 * 3600
TOGETHER = 180  # two devices losing power this close together saw the same cut


def day_bounds(day, tz):
    """Midnight to midnight in local time. A day can have 23 or 25 hours."""
    zone = ZoneInfo(tz)
    start = datetime(day.year, day.month, day.day, tzinfo=zone)
    after = day + timedelta(days=1)
    end = datetime(after.year, after.month, after.day, tzinfo=zone)
    return int(start.timestamp()), int(end.timestamp())


def local_day(at, tz):
    return datetime.fromtimestamp(at, ZoneInfo(tz)).date()


def device_segments(events):
    """What one device can vouch for: (start, end, power or None, event that began it)."""
    out, prev, origin = [], None, None
    for ev in events:
        if prev is None:
            origin = ev["id"]
        else:
            a, b = prev["at"], max(ev["at"], prev["at"])
            if ev["seq"] != prev["seq"] + 1:
                out.append((a, b, None, None))
            elif ev["kind"] == "gap":
                seen = min(max(ev["gap_from"], a), b)
                out.append((a, seen, prev["power"], origin))
                out.append((seen, b, None, None))
            elif ev["kind"] == "beat" and ev["power"] != prev["power"]:
                out.append((a, b, None, None))
            else:
                out.append((a, b, prev["power"], origin))
            if ev["power"] != prev["power"] or ev["kind"] in ("gap", "start"):
                origin = ev["id"]
            ev = dict(ev)
            ev["at"] = b
        prev = ev
    return [s for s in out if s[1] > s[0]]


def load(store):
    """Every device's segments, and the newest answer for each event."""
    answers = {r["event_id"]: r["answer"] for r in store.all("select event_id, answer from answers order by id")}
    devices = {}
    for ev in store.all("select * from events order by device, seq"):
        devices.setdefault(ev["device"], []).append(dict(ev))
    return {d: device_segments(evs) for d, evs in devices.items()}, answers


def _agreed(segments, answers, net=()):
    """Events where a second device lost power at the same moment. Two that only watch the Wi-Fi saw one router, so they do not count."""
    began = {}
    for d, segs in segments.items():
        for a, _, power, origin in segs:
            if power == 0 and answers.get(origin) != "unplugged":
                began.setdefault((d, origin), a)
    runs = sorted((a, d, origin) for (d, origin), a in began.items())
    out = set()
    for i, (a, d, origin) in enumerate(runs):
        for b, other, second in runs[i + 1:]:
            if b - a > TOGETHER:
                break
            if other != d and not (d in net and other in net):
                out |= {origin, second}
    return out


def house(segments, answers, net=()):
    """Join the devices into one list of (start, end, state, reason, opening event)."""
    edges = sorted({t for segs in segments.values() for s in segs for t in s[:2]})
    agreed = _agreed(segments, answers, net)
    spots = {d: 0 for d in segments}
    out = []
    for a, b in zip(edges, edges[1:]):
        here = []
        for d, segs in segments.items():
            while spots[d] < len(segs) and segs[spots[d]][1] <= a:
                spots[d] += 1
            if spots[d] < len(segs) and segs[spots[d]][0] <= a:
                here.append(segs[spots[d]])
        lit = [s for s in here if s[2] == 1]
        off = [s for s in here if s[2] == 0 and answers.get(s[3]) != "unplugged"]
        made = [s for s in lit if answers.get(s[3]) == "generator"]
        said = [s for s in off if answers.get(s[3]) == "cut"]
        if made:
            now = ("dark", "generator", made[0][3])
        elif lit:
            now = ("light", "", lit[0][3])
        elif said:
            now = ("dark", "owner", said[0][3])
        elif any(s[3] in agreed for s in off):
            now = ("dark", "two devices", off[0][3])
        elif off:
            now = ("unsure", "", off[0][3])
        else:
            now = ("unknown", "", None)
        if out and out[-1][1] == a and out[-1][2] == now[0] and out[-1][3] == now[1]:
            out[-1] = (out[-1][0], b) + out[-1][2:]
        else:
            out.append((a, b) + now)
    return out


def timeline(store):
    segments, answers = load(store)
    return house(segments, answers, {r["key"][4:] for r in store.all("select key from settings where key like 'net.%'")})


def covered_until(store):
    """The last moment any device has reported on."""
    return store.one("select max(at) from events")[0] or 0


def tally(line, start, end):
    """Seconds in each state between two moments. The four always add up to the whole."""
    sums = dict.fromkeys(STATES, 0)
    for a, b, state, *_ in line:
        a, b = max(a, start), min(b, end)
        if b > a:
            sums[state] += b - a
    sums["unknown"] += (end - start) - sum(sums.values())
    return sums


def cuts(line, start=None, end=None):
    """Unbroken dark stretches, cut off at the given edges."""
    out = []
    for a, b, state, why, _ in line:
        if state != "dark":
            continue
        a = max(a, start) if start is not None else a
        b = min(b, end) if end is not None else b
        if b <= a:
            continue
        if out and out[-1]["to"] == a:
            out[-1]["to"] = b
            if why not in out[-1]["why"]:
                out[-1]["why"].append(why)
        else:
            out.append({"from": a, "to": b, "why": [why]})
    return out


def by_hour(line, start, end):
    """One letter for each hour. An hour is dark only if more than half of it was."""
    out = []
    for a in range(start, end, 3600):
        b = min(a + 3600, end)
        sums, half = tally(line, a, b), (b - a) / 2
        if sums["light"] >= half:
            state = "light"
        elif sums["dark"] > half:
            state = "dark"
        elif sums["dark"] + sums["unsure"] > half:
            state = "unsure"
        else:
            state = "unknown"
        out.append(LETTER[state])
    return "".join(out)


def day_page(store, day, tz, line=None):
    line = timeline(store) if line is None else line
    start, end = day_bounds(day, tz)
    heard = [[r["device"], r["seq"], r["kind"], r["power"], r["at"], r["gap_from"]] for r in store.all(
        "select * from events where at >= ? and at < ? order by device, seq", start, end)]
    return {
        "date": day.isoformat(), "tz": tz, "start": start, "end": end,
        "seconds": tally(line, start, end), "hours": by_hour(line, start, end),
        "cuts": cuts(line, start, end),
        "events": len(heard),
        "events_sha256": hashlib.sha256(json.dumps(heard, separators=(",", ":")).encode()).hexdigest(),
    }


def open_questions(store):
    """Off events nobody has explained, newest first, unless a second device already did."""
    line = timeline(store)
    asked = {seg[4] for seg in line if seg[2] == "unsure"}
    last = {}
    for r in store.all("select * from events order by device, seq"):
        last[r["device"]] = r
    for r in last.values():  # power is off right now and there is no later report yet
        if r["power"] == 0 and r["kind"] in ("off", "gap", "start"):
            asked.add(r["id"])
    known = {r["event_id"] for r in store.all("select event_id from answers")}
    asked -= known | {None}
    if not asked:
        return []
    marks = ",".join("?" * len(asked))
    return store.all(f"select e.*, d.name from events e join devices d on d.id = e.device"
                     f" where e.id in ({marks}) order by e.at desc", *asked)
