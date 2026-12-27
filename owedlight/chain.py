"""Finished days, each one locked to the day before it.

Every page carries the fingerprint of the page before. Change an old page and every
page after it stops matching. A correction is a new page: the old one stays.
"""

import hashlib
import json
import time
from datetime import timedelta

from . import record

FIRST = "0" * 64


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def fingerprint(n, date, body, created, prev):
    return hashlib.sha256(canonical([n, date, body, created, prev]).encode()).hexdigest()


def append(db, date, body, created):
    last = db.execute("select n, hash from ledger order by n desc limit 1").fetchone()
    n, prev = (last["n"] + 1, last["hash"]) if last else (1, FIRST)
    text = canonical(body)
    db.execute("insert into ledger values (?, ?, ?, ?, ?, ?)",
               (n, date, text, created, prev, fingerprint(n, date, text, created, prev)))
    return n


def pages(store):
    return store.all("select * from ledger order by n")


def latest(store):
    """The page that counts for each date, as {date: page body}."""
    return {r["date"]: json.loads(r["body"]) for r in pages(store)}


def check(rows):
    """Numbers of the pages that do not match, starting from the first bad one."""
    bad, prev, expected = [], FIRST, 1
    for r in rows:
        right = (r["n"] == expected and r["prev"] == prev
                 and r["hash"] == fingerprint(r["n"], r["date"], r["body"], r["created"], r["prev"]))
        if not right or bad:
            bad.append(r["n"])
        prev, expected = r["hash"], expected + 1
    return bad


def close_days(store, now=None):
    """Write a page for every day that is over, and a correction for any day that changed."""
    now = int(now or time.time())
    first = store.one("select min(at) from events")[0]
    if not first:
        return []
    tz = store.get("tz")
    line = record.timeline(store)
    covered = record.covered_until(store)
    written = []
    with store.write() as db:
        have = {r["date"]: json.loads(r["body"]) for r in db.execute("select * from ledger order by n")}
        day = record.local_day(first, tz)
        while True:
            start, end = record.day_bounds(day, tz)
            if end > now or (end > covered and now < end + record.GIVE_UP):
                break
            page = record.day_page(store, day, have.get(day.isoformat(), {}).get("tz", tz), line)
            old = have.get(page["date"])
            if old is None:
                written.append(append(db, page["date"], page, now))
            elif {k: v for k, v in old.items() if k != "corrects"} != page:
                n = db.execute("select max(n) from ledger where date = ?", (page["date"],)).fetchone()[0]
                written.append(append(db, page["date"], {**page, "corrects": n}, now))
            day += timedelta(days=1)
    return written
