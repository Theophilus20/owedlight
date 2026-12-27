"""One SQLite file holds everything the agent knows about one home."""

import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
create table if not exists settings (key text primary key, value text not null);

create table if not exists devices (
  id text primary key, name text not null, secret text not null,
  created integer not null, removed integer);

create table if not exists pair_codes (
  code_hash text primary key, name text not null, expires integer not null, used integer not null default 0);

create table if not exists attempts (what text not null, at integer not null);

-- What a device said, exactly as it said it, plus the corrected time.
create table if not exists events (
  id integer primary key, device text not null references devices(id), seq integer not null,
  kind text not null, power integer not null, at integer not null, at_device integer not null,
  received integer not null, gap_from integer, level integer,
  unique (device, seq));

-- Answers are added, never changed. The newest one counts.
create table if not exists answers (
  id integer primary key, event_id integer not null references events(id),
  answer text not null, at integer not null);

-- One row for each finished day, and one more each time a day is corrected.
create table if not exists ledger (
  n integer primary key, date text not null, body text not null, created integer not null,
  prev text not null, hash text not null);

create table if not exists filed (
  n integer primary key references ledger(n), file_id text not null, name text not null,
  sha1 text not null, filed_at text not null);

create table if not exists contacts (
  role text primary key, name text not null, address text not null);

create table if not exists claims (
  id integer primary key, rule text not null, period text not null, facts text not null,
  to_role text not null, subject text not null, body text not null, record text not null,
  original text not null, worded_by text not null, status text not null default 'draft', created integer not null,
  approved_hash text, approved_at integer, sent_to text, sent_at integer, message_id text, thread_id text,
  remind_on text, outcome text, error text,
  unique (rule, period, to_role));

create table if not exists replies (
  id integer primary key, event_id text unique not null, claim_id integer references claims(id),
  sender text not null, subject text not null, body text not null, at integer not null);

-- Sign-in passes and signed-in browsers, as fingerprints. See signin.py.
create table if not exists passes (hash text primary key, kind text not null, expires integer not null);

create table if not exists log (id integer primary key, at integer not null, what text not null);
"""

DEFAULTS = {
    "tz": "Africa/Lagos",
    "place": "ng",
    "band": "A",
    "line": "",
    "owner": "",
    "account": "",
    "meter": "",
    "inbox": "",
    "started": "",
    "mail_secret": "",
}


def data_dir() -> Path:
    path = Path(os.environ.get("OWEDLIGHT_DATA") or Path.home() / ".owedlight")
    path.mkdir(parents=True, exist_ok=True)
    return path


class Store:
    def __init__(self, path=None):
        self.path = str(path) if path else str(data_dir() / "owedlight.db")
        self.db = sqlite3.connect(self.path, timeout=15, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("pragma foreign_keys = on")
        if self.path != ":memory:":
            self.db.execute("pragma journal_mode = wal")
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    @contextmanager
    def write(self):
        """Everything inside happens, or none of it does."""
        self.db.execute("begin immediate")
        try:
            yield self.db
        except BaseException:
            self.db.execute("rollback")
            raise
        self.db.execute("commit")

    def all(self, sql, *args):
        return self.db.execute(sql, args).fetchall()

    def one(self, sql, *args):
        return self.db.execute(sql, args).fetchone()

    def get(self, key, default=None):
        row = self.one("select value from settings where key = ?", key)
        if row:
            return row["value"]
        return DEFAULTS.get(key, "") if default is None else default

    def set(self, key, value):
        self.db.execute(
            "insert into settings values (?, ?) on conflict (key) do update set value = excluded.value",
            (key, str(value)))

    def get_json(self, key, default):
        raw = self.get(key, "")
        return json.loads(raw) if raw else default

    def secret(self, key):
        """A random value made once and kept."""
        value = self.get(key, "")
        if not value:
            self.db.execute("insert or ignore into settings values (?, ?)", (key, secrets.token_hex(32)))
            value = self.get(key)
        return value

    def note(self, what, now=None):
        self.db.execute("insert into log (at, what) values (?, ?)", (int(now or time.time()), what))
