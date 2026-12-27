import json

import pytest
from conftest import Phone

from owedlight import events, record


def test_same_batch_twice_changes_nothing(store, phone):
    at = phone.make("start", "2026-12-27 00:00", 1)
    raw = phone.raw(at)
    sign = events.signature(phone.secret, raw)
    assert events.accept(store, phone.id, raw, sign, now=at)["saved"] == 1
    assert events.accept(store, phone.id, raw, sign, now=at + 900)["saved"] == 0
    assert store.one("select count(*) from events")[0] == 1


def test_wrong_signature_other_device_and_changed_text(store, phone):
    at = phone.make("start", "2026-12-27 00:00", 1)
    raw = phone.raw(at)
    good = events.signature(phone.secret, raw)
    other = Phone(store, "Other")
    for device, body, sign in [
        (phone.id, raw, "00" * 32), (phone.id, raw.replace(b'"power": 1', b'"power": 0'), good),
        (other.id, raw, events.signature(other.secret, raw)), ("nobody", raw, good), (phone.id, raw, ""),
    ]:
        with pytest.raises(events.Refused):
            events.accept(store, device, body, sign, now=at)
    assert store.one("select count(*) from events")[0] == 0


def test_removed_device_is_refused(store, phone):
    at = phone.make("start", "2026-12-27 00:00", 1)
    events.remove_device(store, phone.id)
    with pytest.raises(events.Refused):
        phone.send(at)


def test_events_kept_while_offline_arrive_with_their_own_times(store, phone):
    phone.say("start", "2026-12-27 00:00", 1)
    phone.make("off", "2026-12-27 14:25", 0)
    phone.make("on", "2026-12-27 16:05", 1)
    phone.send("2026-12-27 16:06")
    rows = store.all("select * from events order by seq")
    assert [r["at"] for r in rows[1:]] == [phone.at("2026-12-27 14:25"), phone.at("2026-12-27 16:05")]
    assert rows[1]["received"] == phone.at("2026-12-27 16:06")


def test_wrong_phone_clock_is_corrected(store, phone):
    real = phone.at("2026-12-27 10:00")
    fast = real + 1200  # the phone is 20 minutes ahead
    raw = phone.raw(fast, [{"seq": 1, "kind": "off", "power": 0, "at": (fast - 60) * 1000}])
    events.accept(store, phone.id, raw, events.signature(phone.secret, raw), now=real)
    row = store.one("select * from events")
    assert row["at"] == real - 60 and row["at_device"] == fast - 60


@pytest.mark.parametrize("bad", [
    {"seq": 0}, {"seq": True}, {"seq": "1"}, {"kind": "claim"}, {"power": 2}, {"power": None},
    {"at": None}, {"at": -5}, {"at": 9e15}, {"kind": "gap"}, {"level": 900}, {"level": "x"},
])
def test_bad_fields_save_nothing(store, phone, bad):
    at = phone.at("2026-12-27 10:00")
    good = {"seq": 1, "kind": "start", "power": 1, "at": at * 1000}
    raw = phone.raw(at, [good, {**good, "seq": 2, **bad}])
    with pytest.raises(events.Refused):
        events.accept(store, phone.id, raw, events.signature(phone.secret, raw), now=at)
    assert store.one("select count(*) from events")[0] == 0


def test_future_and_ancient_events_are_refused(store, phone):
    at = phone.at("2026-12-27 10:00")
    for when in (at + 60, at - 60 * 86400):
        raw = phone.raw(at, [{"seq": 1, "kind": "start", "power": 1, "at": when * 1000}])
        with pytest.raises(events.Refused):
            events.accept(store, phone.id, raw, events.signature(phone.secret, raw), now=at)


def test_not_json_and_not_a_list(store, phone):
    for raw in (b"hello", b"[]", b"5", json.dumps({"device": phone.id, "sent": 1, "events": []}).encode()):
        with pytest.raises(events.Refused):
            events.accept(store, phone.id, raw, events.signature(phone.secret, raw), now=5)


def test_code_works_once_and_expires(store):
    code = events.new_code(store, "Kitchen phone", now=1000)
    assert events.pair(store, code.lower().replace("-", " "), now=1001)["name"] == "Kitchen phone"
    with pytest.raises(events.Refused):
        events.pair(store, code, now=1002)
    late = events.new_code(store, "Late", now=2000)
    with pytest.raises(events.Refused):
        events.pair(store, late, now=2000 + events.CODE_LIFE + 1)


def test_guessing_codes_is_stopped(store):
    code = events.new_code(store, "Phone", now=1000)
    for _ in range(events.TRIES):
        with pytest.raises(events.Refused):
            events.pair(store, "AAAA-AAAA", now=1001)
    with pytest.raises(events.Refused, match="Too many"):
        events.pair(store, code, now=1002)
    later = 1003 + events.CODE_LIFE
    assert events.pair(store, events.new_code(store, "Phone", now=later), now=later)


def test_a_device_can_answer_only_about_itself(store, phone):
    other = Phone(store, "Other")
    phone.say("start", "2026-12-27 00:00", 1)
    phone.say("off", "2026-12-27 10:00", 0)
    with pytest.raises(events.Refused):
        events.answer(store, phone.event(), "cut", device=other.id)
    raw = json.dumps({"device": phone.id, "seq": 2, "answer": "cut"}).encode()
    events.signed_answer(store, phone.id, raw, events.signature(phone.secret, raw))
    assert store.one("select answer from answers")["answer"] == "cut"
    with pytest.raises(events.Refused):
        events.answer(store, phone.event(1), "cut")  # power was on


def test_question_appears_while_the_power_is_still_off(store, phone):
    phone.say("start", "2026-12-27 00:00", 1)
    phone.say("off", "2026-12-27 10:00", 0)
    assert len(record.open_questions(store)) == 1
    events.answer(store, phone.event(), "cut")
    assert record.open_questions(store) == []


def test_a_stranger_cannot_use_up_your_tries(store):
    code = events.new_code(store, "Phone", now=1000)
    for i in range(20):  # one home has a whole block of IPv6 addresses
        with pytest.raises(events.Refused):
            events.pair(store, "AAAA-AAAA", now=1001, address=f"2001:db8:1:2::{i:x}")
    assert store.one("select count(*) from attempts")[0] == events.TRIES
    assert events.pair(store, code, now=1002, address="198.51.100.7")["name"] == "Phone"


def test_guessing_from_many_places_is_stopped_too(store, monkeypatch):
    monkeypatch.setattr(events, "ALL_TRIES", 30)
    code = events.new_code(store, "Phone", now=1000)
    for i in range(40):
        with pytest.raises(events.Refused):
            events.pair(store, "AAAA-AAAA", now=1001, address=f"198.51.100.{i}")
    with pytest.raises(events.Refused, match="Too many"):
        events.pair(store, code, now=1002, address="203.0.113.1")


def test_a_clock_set_back_a_little_is_fine_and_a_lot_is_told_apart(store, phone):
    at = phone.at("2026-12-27 10:00")
    raw = phone.raw(at, [{"seq": 1, "kind": "start", "power": 1, "at": at * 1000 + 6000}])
    assert events.accept(store, phone.id, raw, events.signature(phone.secret, raw), now=at)["saved"] == 1
    assert store.one("select at from events")[0] == at
    raw = phone.raw(at, [{"seq": 2, "kind": "beat", "power": 1, "at": at * 1000 + 60000}])
    with pytest.raises(events.Unreadable) as e:  # the device leaves this one out. It does not think it was disconnected
        events.accept(store, phone.id, raw, events.signature(phone.secret, raw), now=at)
    assert e.value.status == 400 and events.Refused.status == 403


def test_a_signature_in_strange_letters(store, phone):
    raw = phone.raw(phone.at("2026-12-27 10:00"), [])
    with pytest.raises(events.Refused, match="signature"):
        events.accept(store, phone.id, raw, "\u00e9" * 64)
