import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from owedlight import events  # noqa: E402
from owedlight.store import Store  # noqa: E402


@pytest.fixture
def store():
    s = Store(":memory:")
    yield s
    s.close()


class Phone:
    """A paired device that signs what it sends, like the real one."""

    def __init__(self, store, name="Phone", tz="Africa/Lagos"):
        self.store, self.tz, self.seq = store, tz, 0
        got = events.pair(store, events.new_code(store, name, now=1), now=1)
        self.id, self.secret = got["id"], got["secret"]
        self.waiting, self.sense = [], ""

    def at(self, text):
        return int(datetime.fromisoformat(text).replace(tzinfo=ZoneInfo(self.tz)).timestamp())

    def make(self, kind, when, power, **more):
        self.seq += 1
        at = when if isinstance(when, int) else self.at(when)
        self.waiting.append({"seq": self.seq, "kind": kind, "power": power, "at": at * 1000, **more})
        return at

    def raw(self, sent, batch=None):
        import json
        body = {"device": self.id, "sent": sent * 1000, "events": batch or self.waiting, **({"sense": self.sense} if self.sense else {})}
        return json.dumps(body).encode()

    def send(self, now):
        now = now if isinstance(now, int) else self.at(now)
        raw = self.raw(now)
        self.waiting = []
        return events.accept(self.store, self.id, raw, events.signature(self.secret, raw), now=now)

    def say(self, kind, when, power, **more):
        return self.send(self.make(kind, when, power, **more))

    def event(self, seq=None):
        return self.store.one("select * from events where device = ? and seq = ?", self.id, seq or self.seq)["id"]


@pytest.fixture
def phone(store):
    return Phone(store)


def day(text):
    from datetime import date
    return date.fromisoformat(text)
