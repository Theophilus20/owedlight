"""The laptop sensor, with a pretend clock and a pretend plug, sending to a real door."""

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "laptop"))
import watch  # noqa: E402

from owedlight import door, events, record, web  # noqa: E402
from owedlight.store import Store  # noqa: E402


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("OWEDLIGHT_DATA", str(tmp_path))
    server = web.in_background(door.make(Store))
    store = Store()
    clock = {"now": time.time() - 7200, "power": 1}
    said = []
    w = watch.Watcher(f"http://127.0.0.1:{server.server_port}", tmp_path / "laptop.json",
                      lambda: clock["power"], lambda: clock["now"], lambda *a: said.append(a))
    w.pair(events.new_code(store, "Laptop"))

    def run(seconds, power=None, step=2):
        if power is not None:
            clock["power"] = power
        for _ in range(int(seconds / step)):
            clock["now"] += step
            w.look()
    yield w, store, run, clock, tmp_path
    store.close()
    server.shutdown()
    server.server_close()


def kinds(store):
    return [r["kind"] for r in store.all("select kind from events where kind != 'beat' order by id")]


def test_a_flicker_is_ignored_and_a_cut_is_timed(setup):
    w, store, run, clock, _ = setup
    run(20)
    run(2, 0)
    run(20, 1)
    went = clock["now"] + 2
    run(60, 0)
    run(60, 1)
    clock["now"] = time.time()  # the door corrects a clock that is wrong, so send with the right one
    w.send()
    assert kinds(store) == ["start", "off", "on"]
    assert abs(store.one("select at from events where kind = 'off'")["at"] - went) <= 1
    assert w.me["queue"] == []


def test_events_wait_while_the_router_is_dead(setup):
    w, store, run, clock, folder = setup
    run(20)
    w.send()
    door_address, w.url = w.url, "http://127.0.0.1:0"
    run(300, 0)
    w.send()
    assert len(w.me["queue"]) >= 1 and kinds(store) == ["start"]
    # The laptop restarts. Nothing is lost.
    again = watch.Watcher(door_address, folder / "laptop.json", lambda: clock["power"], lambda: clock["now"], lambda *a: None)
    assert again.me["queue"] == w.me["queue"]
    again.send()
    assert kinds(store) == ["start", "off"]


def test_sleep_becomes_unknown_time(setup):
    w, store, run, clock, _ = setup
    run(40)
    clock["now"] += 3600
    run(40)
    w.send()
    assert kinds(store) == ["start", "gap"]
    unknown = record.tally(record.timeline(store), int(clock["now"]) - 5000, int(clock["now"]))["unknown"]
    assert unknown >= 3500


def test_a_removed_laptop_is_refused(setup):
    w, store, run, _, _ = setup
    events.remove_device(store, w.me["id"])
    run(20)
    w.send()
    assert w.me["queue"] and kinds(store) == []


def test_a_laptop_can_disconnect(setup):
    w, store, run, clock, folder = setup
    run(20)
    clock["now"] = time.time()
    w.me["last"] = clock["now"] - 1
    assert w.leave() and not (folder / "laptop.json").exists()
    assert store.one("select count(*) from devices where removed is null")[0] == 0
    assert store.one("select count(*) from events")[0] >= 2  # what it saw stays


def test_a_laptop_stays_connected_when_nobody_answers(setup):
    w, store, run, clock, folder = setup
    run(20)
    w.url = "http://127.0.0.1:9"
    assert not w.leave() and (folder / "laptop.json").exists() and w.me["queue"]
    assert store.one("select count(*) from devices where removed is null")[0] == 1


def test_a_clock_moved_back_does_not_block_the_laptop(setup):
    w, store, run, clock, _ = setup
    door_address, w.url = w.url, "http://127.0.0.1:9"
    run(20)
    run(60, 0)
    clock["now"] -= 5400
    run(20)
    w.url = door_address
    w.send()
    assert w.me["queue"] == [] and not w.refused and kinds(store) == ["start", "off", "start"]
    line = record.timeline(store)
    assert line[-1][2] == "unknown" or any(s[2] == "unknown" for s in line)  # nobody guesses about the change


def test_one_bad_report_does_not_hold_up_the_rest(setup):
    w, store, run, clock, _ = setup
    run(20)
    first = w.me["seq"]  # one line, or two near the end of an hour
    for i in range(1500):  # a long time offline, and one report older than the door accepts
        w.add("beat", clock["now"] - (100 * 86400 if i == 700 else 1))
    w.send()
    assert w.me["queue"] == [] and store.one("select count(*) from events")[0] == first + 1499
    assert store.one("select count(*) from events where seq = ?", first + 701)[0] == 0


def test_an_answer_cut_off_in_the_middle_does_not_stop_the_laptop(setup, monkeypatch):
    import http.client
    w, store, run, _, _ = setup
    run(20)

    def broken(*a, **k):
        raise http.client.IncompleteRead(b"")
    monkeypatch.setattr(w, "post", broken)
    w.send()
    assert w.me["queue"] and w.leave() is False
