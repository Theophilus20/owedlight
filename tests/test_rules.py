import pytest
from conftest import Phone

from owedlight import chain, record, rules

H = 3600


def pages(best, start="2026-12-27", unsure=0, unknown=0):
    """Finished days with the given dark hours."""
    from datetime import date, timedelta
    first, out = date.fromisoformat(start), {}
    for i, dark in enumerate(best):
        d = (first + timedelta(days=i)).isoformat()
        out[d] = {"start": 0, "end": 24 * H, "seconds": {
            "dark": int(dark * H), "unsure": int(unsure * H), "unknown": int(unknown * H),
            "light": int((24 - dark - unsure - unknown) * H)}}
    return out


def band(p, band="A"):
    return rules.hours_per_day(rules.book()["ng-band"], p, [], band, 0, "Africa/Lagos")


@pytest.mark.parametrize("dark,state", [
    ([4, 4, 4], "fine"),            # exactly 20 hours a day
    ([4, 4, 4.01], "ask"),          # one half-minute under, over three days
    ([4, 4], "watching"),           # too few days
    ([11] * 7, "full"),
    ([11] * 6 + [4], "ask"),        # one good day breaks the seven
    ([11] * 6, "ask"),
    ([0, 0, 8], "fine"),            # a bad day inside a good average
])
def test_band_a_edges(dark, state):
    assert band(pages(dark))["state"] == state


def test_doubtful_hours_go_to_the_company():
    assert band(pages([3, 3, 3], unsure=3))["state"] == "fine"
    assert band(pages([3, 3, 3], unknown=15))["state"] == "fine"
    got = band(pages([11, 11, 11], unsure=2, unknown=1))
    assert got["average"] == 13 and got["sure_average"] == 10


def test_only_the_newest_unbroken_run_counts():
    old = pages([11] * 5, start="2026-12-01")
    got = band({**old, **pages([4, 4, 4])})
    assert got["first"] == "2026-12-27" and got["state"] == "fine"
    assert band(pages([11] * 12))["days"] == 7


def test_days_with_nothing_recorded_do_not_count_as_watched():
    p = pages([11, 11])
    p["2026-12-29"] = {"start": 0, "end": 24 * H, "seconds": {"dark": 0, "unsure": 0, "unknown": 24 * H, "light": 0}}
    assert band(p)["state"] == "watching"


def test_every_band_and_a_missing_band():
    for name, promise in {"A": 20, "B": 16, "C": 12, "D": 8, "E": 4}.items():
        assert band(pages([24 - promise] * 3), name)["state"] == "fine"
        assert band(pages([24 - promise + 0.1] * 3), name)["state"] == "ask"
    assert band(pages([11] * 7), "")["state"] == "watching"


def dark(*spans):
    return [(a, b, "dark", "owner", 1) for a, b in spans]


def test_four_cuts_are_not_enough_and_five_are(store):
    p = Phone(store, tz="Europe/London")
    rule = rules.book()["gb-many-cuts"]
    spans = [(p.at(f"2026-{m:02d}-10 10:00"), p.at(f"2026-{m:02d}-10 13:00")) for m in (4, 5, 6, 7, 8)]
    now = p.at("2026-12-27 12:00")

    def run(s, when=now):
        return rules.count_cuts(rule, {}, dark(*s), "", when, "Europe/London")
    assert run(spans[:4])["state"] == "watching"
    assert run(spans)["state"] == "claim" and run(spans)["have"] == 5
    short = spans[:4] + [(spans[4][0], spans[4][1] - 1)]  # one second under three hours
    assert run(short)["state"] == "watching"
    march = [(p.at("2026-03-31 10:00"), p.at("2026-03-31 15:00"))]
    assert run(march + spans[:4])["have"] == 4
    assert run(spans, p.at("2027-04-01 09:00"))["have"] == 0


@pytest.mark.parametrize("length,state,amount", [
    (12 * H, "watching", None), (12 * H + 1, "auto", 100), (24 * H - 1, "auto", 100),
    (24 * H, "auto", 145), (36 * H, "auto", 190)])
def test_long_cut_in_britain(length, state, amount):
    got = rules.long_cut(rules.book()["gb-long-cut"], {}, dark((0, length)), "", 0, "Europe/London")
    assert got["state"] == state and got.get("amount") == amount


def test_long_cut_in_new_york_gives_a_date_for_the_food_list(store):
    p = Phone(store, tz="America/New_York")
    a, b = p.at("2026-12-01 08:00"), p.at("2026-12-06 09:00")
    got = rules.long_cut(rules.book()["ny-long-cut"], {}, dark((a, b)), "", 0, "America/New_York")
    assert got["amount"] == 50 and got["list_by"] == "2026-12-20"


def test_every_rule_names_a_source_and_the_day_it_was_checked():
    for rule in rules.book().values():
        assert rule["sources"] and all(s["url"].startswith("https://") for s in rule["sources"])
        assert rule["checked"] >= "2026-12-26" and rule["limit"]
    assert {r["place"] for r in rules.book().values()} == set(rules.PLACES)


def test_from_events_to_a_verdict(store, phone):
    phone.say("start", "2026-12-20 00:00", 1)
    from owedlight import events
    for d in range(20, 27):
        phone.say("off", f"2026-12-{d} 06:00", 0)
        events.answer(store, phone.event(), "cut")
        phone.say("on", f"2026-12-{d} 17:00", 1)
    now = phone.say("beat", "2026-12-27 00:58", 1)["time"] // 1000
    chain.close_days(store, now)
    got = rules.judge("ng", "A", chain.latest(store), record.timeline(store), now, "Africa/Lagos")
    assert got[0]["state"] == "full" and got[0]["average"] == 13 and got[0]["short_days"] == 7
