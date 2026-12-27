"""The rulebook. Plain code compares finished days with a published rule. No AI is used here.

Hours nobody can vouch for are given to the power company. A shortfall is reported only
when it would still be there if every doubtful hour had been light.
"""

import json
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).parent
PLACES = {"ng": "Nigeria", "gb": "Great Britain", "ny": "New York"}


@lru_cache
def book():
    return {r["id"]: r for r in (json.loads(p.read_text(encoding="utf-8")) for p in sorted(HERE.glob("*.json")))}


def for_place(place):
    return [r for r in book().values() if r["place"] == place]


def hours(seconds):
    """Hours to one decimal, always rounded in the power company's favour for light."""
    return -(-int(seconds) * 10 // 3600) / 10


def _best_light(page):
    """The most light the day could have had."""
    return page["end"] - page["start"] - page["seconds"]["dark"]


def _period(days):
    return days[0], days[-1]


def hours_per_day(rule, pages, line, band, now, tz):
    promised = rule["bands"].get(band)
    out = {"rule": rule["id"], "state": "watching", "promised": promised, "band": band,
           "need": rule["min_days"], "have": 0}
    days = sorted(pages)
    if not days or promised is None:
        return out
    # The newest unbroken run of finished days, seven at most.
    run = [days[-1]]
    for d in reversed(days[:-1]):
        if len(run) == rule["full_days"] or date.fromisoformat(run[0]) - date.fromisoformat(d) != timedelta(days=1):
            break
        run.insert(0, d)
    watched = [d for d in run if pages[d]["seconds"]["unknown"] < (pages[d]["end"] - pages[d]["start"])]
    out["have"] = len(watched)
    if len(watched) < rule["min_days"]:
        return out
    best = {d: _best_light(pages[d]) for d in run}
    sure = {d: pages[d]["seconds"]["light"] for d in run}
    short = [d for d in run if best[d] < promised * 3600]
    total = sum(best.values())
    out.update(first=run[0], last=run[-1], days=len(run), short_days=len(short),
               average=hours(total / len(run)), sure_average=int(sum(sure.values()) / len(run) / 360) / 10,
               daily=[[d, hours(best[d])] for d in run])
    if total < promised * 3600 * len(run):
        out["state"] = "full" if len(run) == rule["full_days"] and len(short) == len(run) else "ask"
    else:
        out["state"] = "fine"
    return out


def _whole_cuts(line, tz):
    from ..record import cuts
    return cuts(line)


def count_cuts(rule, pages, line, band, now, tz):
    today = datetime.fromtimestamp(now, ZoneInfo(tz)).date()
    month, day = map(int, rule["year_starts"].split("-"))
    begin = date(today.year, month, day)
    if today < begin:
        begin = date(today.year - 1, month, day)
    finish = date(begin.year + 1, month, day) - timedelta(days=1)
    start = int(datetime(begin.year, month, day, tzinfo=ZoneInfo(tz)).timestamp())
    found = [c for c in _whole_cuts(line, tz)
             if c["from"] >= start and c["to"] - c["from"] >= rule["cut_hours"] * 3600]
    need = rule["more_than"] + 1
    return {"rule": rule["id"], "state": "claim" if len(found) >= need else "watching",
            "have": len(found), "need": need, "first": begin.isoformat(), "last": finish.isoformat(),
            "amount": rule["amount"], "currency": rule["currency"],
            "cuts": [[c["from"], c["to"]] for c in found]}


def long_cut(rule, pages, line, band, now, tz, one=None):
    longest = one or max(_whole_cuts(line, tz), key=lambda c: c["to"] - c["from"], default=None)
    seconds = longest["to"] - longest["from"] if longest else 0
    over = seconds - rule["after_hours"] * 3600
    out = {"rule": rule["id"], "state": "watching", "have": int(seconds / 360) / 10, "need": rule["after_hours"]}
    if over <= 0:
        return out
    steps = int(over // (rule["step_hours"] * 3600))
    amount = rule["amount"] + steps * rule["step_amount"]
    out.update(state="auto", cuts=[[longest["from"], longest["to"]]], amount=amount, currency=rule["currency"],
               first=datetime.fromtimestamp(longest["from"], ZoneInfo(tz)).date().isoformat(),
               last=datetime.fromtimestamp(longest["to"], ZoneInfo(tz)).date().isoformat())
    if "list_within_days" in rule:
        ends = datetime.fromtimestamp(longest["to"], ZoneInfo(tz)).date()
        out["list_by"] = (ends + timedelta(days=rule["list_within_days"])).isoformat()
    return out


KINDS = {"hours_per_day": hours_per_day, "count_cuts": count_cuts, "long_cut": long_cut}


def judge(place, band, pages, line, now, tz):
    """What each rule for this place says about the record so far."""
    return [KINDS[r["kind"]](r, pages, line, band, now, tz) for r in for_place(place)]


def due(place, band, pages, line, now, tz):
    """What letters can be written about. `judge` shows the longest cut. Here every cut past the limit counts, oldest first."""
    out = []
    for r in for_place(place):
        if r["kind"] == "long_cut":
            found = [long_cut(r, pages, line, band, now, tz, c) for c in _whole_cuts(line, tz)]
            out += [x for x in found if x["state"] == "auto"]
        else:
            out.append(KINDS[r["kind"]](r, pages, line, band, now, tz))
    return out
