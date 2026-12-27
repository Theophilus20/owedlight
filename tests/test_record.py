from conftest import Phone, day

from owedlight import chain, events, record

TZ = "Africa/Lagos"
H = 3600


def test_cut_across_midnight_is_split(store, phone):
    phone.say("start", "2026-12-27 00:00", 1)
    phone.say("off", "2026-12-27 22:30", 0)
    events.answer(store, phone.event(), "cut")
    phone.say("on", "2026-12-28 01:15", 1)
    phone.say("beat", "2026-12-29 00:00", 1)
    a = record.day_page(store, day("2026-12-27"), TZ)
    b = record.day_page(store, day("2026-12-28"), TZ)
    assert a["seconds"]["dark"] == 1.5 * H and a["seconds"]["light"] == 22.5 * H
    assert b["seconds"]["dark"] == 1.25 * H and b["seconds"]["light"] == 22.75 * H
    assert a["hours"] == "L" * 23 + "D"
    whole = record.cuts(record.timeline(store))
    assert len(whole) == 1 and whole[0]["to"] - whole[0]["from"] == 2.75 * H


def test_cut_across_new_year(store, phone):
    phone.say("start", "2026-12-31 12:00", 1)
    phone.say("off", "2026-12-31 23:00", 0)
    events.answer(store, phone.event(), "cut")
    phone.say("on", "2027-01-01 02:00", 1)
    assert record.day_page(store, day("2026-12-31"), TZ)["seconds"]["dark"] == H
    assert record.day_page(store, day("2027-01-01"), TZ)["seconds"]["dark"] == 2 * H


def test_every_day_adds_up(store, phone):
    phone.say("start", "2026-12-27 09:13", 1)
    phone.say("off", "2026-12-27 14:25", 0)
    phone.say("on", "2026-12-27 16:05", 1)
    phone.say("gap", "2026-12-28 08:00", 1, gap_from=phone.at("2026-12-28 02:00") * 1000)
    for d in ("2026-12-27", "2026-12-28"):
        page = record.day_page(store, day(d), TZ)
        assert sum(page["seconds"].values()) == page["end"] - page["start"] == 24 * H


def test_uk_clock_change_days(store):
    p = Phone(store, tz="Europe/London")
    p.say("start", "2027-03-27 00:00", 1)
    p.say("beat", "2027-03-30 00:00", 1)
    short = record.day_page(store, day("2027-03-28"), "Europe/London")
    assert short["seconds"]["light"] == 23 * H and len(short["hours"]) == 23
    start, end = record.day_bounds(day("2027-10-31"), "Europe/London")
    assert end - start == 25 * H


def test_unanswered_is_not_dark(store, phone):
    phone.say("start", "2026-12-27 00:00", 1)
    phone.say("off", "2026-12-27 10:00", 0)
    phone.say("on", "2026-12-27 14:00", 1)
    page = record.day_page(store, day("2026-12-27"), TZ)
    assert page["seconds"]["dark"] == 0 and page["seconds"]["unsure"] == 4 * H
    assert [q["seq"] for q in record.open_questions(store)] == [2]


def test_unplugged_is_unknown_and_can_be_changed(store, phone):
    phone.say("start", "2026-12-27 00:00", 1)
    phone.say("off", "2026-12-27 10:00", 0)
    ev = phone.event()
    phone.say("on", "2026-12-27 14:00", 1)
    events.answer(store, ev, "unplugged")
    assert record.day_page(store, day("2026-12-27"), TZ)["seconds"]["unknown"] == 14 * H
    events.answer(store, ev, "cut")
    assert record.day_page(store, day("2026-12-27"), TZ)["seconds"]["dark"] == 4 * H
    assert store.one("select count(*) from answers")[0] == 2


def test_two_devices_agree_without_a_question(store, phone):
    other = Phone(store, "Laptop")
    for p in (phone, other):
        p.say("start", "2026-12-27 00:00", 1)
    phone.say("off", "2026-12-27 10:00:00", 0)
    other.say("off", "2026-12-27 10:00:04", 0)
    phone.say("on", "2026-12-27 12:00:00", 1)
    other.say("on", "2026-12-27 12:00:02", 1)
    phone.say("beat", "2026-12-27 12:58", 1)
    page = record.day_page(store, day("2026-12-27"), TZ)
    assert page["seconds"]["dark"] == 2 * H - 4
    assert record.open_questions(store) == []


def test_one_lit_device_means_light(store, phone):
    other = Phone(store, "Laptop")
    for p in (phone, other):
        p.say("start", "2026-12-27 00:00", 1)
    phone.say("off", "2026-12-27 10:00", 0)
    events.answer(store, phone.event(), "cut")
    phone.say("on", "2026-12-27 12:00", 1)
    other.say("beat", "2026-12-27 13:00", 1)
    assert record.day_page(store, day("2026-12-27"), TZ)["seconds"]["dark"] == 0


def test_generator_hours_are_dark(store, phone):
    phone.say("start", "2026-12-27 00:00", 1)
    phone.say("off", "2026-12-27 10:00", 0)
    events.answer(store, phone.event(), "cut")
    phone.say("on", "2026-12-27 10:10", 1)
    events.answer(store, phone.event(), "generator")
    phone.say("off", "2026-12-27 15:00", 0)
    events.answer(store, phone.event(), "cut")
    phone.say("on", "2026-12-27 15:05", 1)
    phone.say("beat", "2026-12-27 18:00", 1)
    line = record.timeline(store)
    assert record.tally(line, phone.at("2026-12-27 00:00"), phone.at("2026-12-27 18:00"))["dark"] == 5 * H + 300
    assert record.cuts(line)[0]["why"] == ["owner", "generator"]


def test_lost_event_makes_the_stretch_unknown(store, phone):
    phone.say("start", "2026-12-27 00:00", 1)
    phone.make("off", "2026-12-27 10:00", 0)
    phone.waiting = []  # never arrives
    phone.say("on", "2026-12-27 14:00", 1)
    assert record.day_page(store, day("2026-12-27"), TZ)["seconds"]["light"] == 0


def test_time_after_the_last_report_is_not_claimed(store, phone):
    phone.say("start", "2026-12-27 00:00", 1)
    phone.say("beat", "2026-12-27 08:58", 1)
    page = record.day_page(store, day("2026-12-27"), TZ)
    assert page["seconds"]["light"] == 8 * H + 58 * 60
    assert page["seconds"]["unknown"] == 24 * H - (8 * H + 58 * 60)


def test_phone_asleep_is_unknown(store, phone):
    phone.say("start", "2026-12-27 00:00", 1)
    phone.say("gap", "2026-12-27 09:00", 1, gap_from=phone.at("2026-12-27 03:00") * 1000)
    phone.say("beat", "2026-12-27 10:00", 1)
    s = record.tally(record.timeline(store), phone.at("2026-12-27 00:00"), phone.at("2026-12-27 10:00"))
    assert s == {"light": 4 * H, "dark": 0, "unsure": 0, "unknown": 6 * H}


def test_days_close_only_when_covered(store, phone):
    phone.say("start", "2026-12-27 00:00", 1)
    phone.say("beat", "2026-12-27 23:58", 1)
    assert chain.close_days(store, phone.at("2026-12-28 00:10")) == []
    phone.say("beat", "2026-12-28 00:58", 1)
    assert chain.close_days(store, phone.at("2026-12-28 01:00")) == [1]
    assert chain.close_days(store, phone.at("2026-12-28 02:00")) == []


def test_silent_device_closes_after_two_days(store, phone):
    phone.say("start", "2026-12-27 00:00", 1)
    phone.say("beat", "2026-12-27 12:00", 1)
    assert chain.close_days(store, phone.at("2026-12-29 23:00")) == []
    assert chain.close_days(store, phone.at("2026-12-30 00:30")) == [1]


def test_late_answer_adds_a_correction_and_keeps_the_old_page(store, phone):
    phone.say("start", "2026-12-27 00:00", 1)
    phone.say("off", "2026-12-27 10:00", 0)
    ev = phone.event()
    phone.say("on", "2026-12-27 14:00", 1)
    phone.say("beat", "2026-12-28 00:58", 1)
    chain.close_days(store, phone.at("2026-12-28 01:00"))
    events.answer(store, ev, "cut")
    assert chain.close_days(store, phone.at("2026-12-28 02:00")) == [2]
    rows = chain.pages(store)
    assert [r["date"] for r in rows] == ["2026-12-27", "2026-12-27"]
    assert chain.latest(store)["2026-12-27"]["corrects"] == 1
    assert chain.latest(store)["2026-12-27"]["seconds"]["dark"] == 4 * H
    assert chain.close_days(store, phone.at("2026-12-28 03:00")) == []
    assert chain.check(rows) == []


def test_changing_one_page_breaks_every_page_after_it(store, phone):
    phone.say("start", "2026-12-27 00:00", 1)
    phone.say("beat", "2026-12-31 01:00", 1)
    assert chain.close_days(store, phone.at("2026-12-31 01:05")) == [1, 2, 3, 4]
    body = store.one("select body from ledger where n = 2")["body"]
    store.db.execute("update ledger set body = ? where n = 2", (body.replace('"light":86400', '"light":3600'),))
    assert chain.check(chain.pages(store)) == [2, 3, 4]
    store.db.execute("delete from ledger where n = 1")
    assert chain.check(chain.pages(store)) == [2, 3, 4]


def test_two_devices_at_different_times_do_not_confirm_each_other(store, phone):
    other = Phone(store, "Laptop")
    for p in (phone, other):
        p.say("start", "2026-12-27 00:00", 1)
    phone.say("off", "2026-12-27 10:00", 0)
    other.say("off", "2026-12-27 10:30", 0)
    phone.say("on", "2026-12-27 12:00", 1)
    other.say("on", "2026-12-27 12:00", 1)
    assert record.day_page(store, day("2026-12-27"), TZ)["seconds"]["dark"] == 0
    first = record.open_questions(store)
    assert len(first) == 1  # one question at a time
    events.answer(store, first[0]["id"], "unplugged")
    assert len(record.open_questions(store)) == 1


def test_two_phones_on_one_router_are_not_two_opinions(store, phone):
    """Where a browser hides the charger the phone watches the Wi-Fi, and a router can stop without a power cut."""
    other = Phone(store, "iPhone")
    for p in (phone, other):
        p.sense = "net"
        p.say("start", "2026-12-20 06:00", 1)
    phone.say("off", "2026-12-20 10:00", 0), other.say("off", "2026-12-20 10:00", 0)
    assert len(record.open_questions(store)) == 2
    third = Phone(store, "Laptop")  # this one sees its charger
    third.say("start", "2026-12-20 06:00", 1), third.say("off", "2026-12-20 10:01", 0)
    for p in (phone, other, third):
        p.say("beat", "2026-12-20 12:00", 0)
    assert record.tally(record.timeline(store), phone.at("2026-12-20 10:02"), phone.at("2026-12-20 12:00"))["dark"] == 118 * 60
