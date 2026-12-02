"""SQLite storage. Content columns are encrypted; only index columns are plaintext."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS buffer (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    session TEXT NOT NULL,
    source TEXT NOT NULL,          -- typed | active | passive | remember
    speaker TEXT NOT NULL,         -- owner | other | ash
    text_enc BLOB NOT NULL,
    extracted INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS buffer_ts ON buffer(ts);

CREATE TABLE IF NOT EXISTS records (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,            -- person | commitment | event | fact
    data_enc BLOB NOT NULL,
    name_key TEXT,                 -- keyed hash of a person's name, for lookups
    due_ts REAL,                   -- commitments only
    status TEXT,                   -- commitments: open | done | cancelled
    last_mentioned REAL,           -- persons only
    review_state TEXT,             -- persons: NULL | pending
    review_since REAL,
    notify_state TEXT NOT NULL DEFAULT '',
    source_ref TEXT NOT NULL,      -- buffer:<id> | direct:<id> | contacts
    created REAL NOT NULL,
    updated REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS records_kind ON records(kind);
CREATE INDEX IF NOT EXISTS records_source ON records(source_ref);
CREATE INDEX IF NOT EXISTS records_name ON records(name_key);

CREATE TABLE IF NOT EXISTS vault (
    id TEXT PRIMARY KEY,
    text_enc BLOB NOT NULL,
    said_by_enc BLOB,
    source_ref TEXT NOT NULL,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS vault_source ON vault(source_ref);

CREATE TABLE IF NOT EXISTS actions (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,            -- send_sms | send_email | whatsapp | vault_unlock
    payload_enc BLOB NOT NULL,
    status TEXT NOT NULL,          -- pending | confirmed | cancelled | done | failed
    session TEXT,
    result TEXT,
    created REAL NOT NULL,
    updated REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    title_enc BLOB NOT NULL,
    body_enc BLOB NOT NULL,
    ref TEXT
);

CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL           -- never contains message content
);

CREATE TABLE IF NOT EXISTS activity (
    ts REAL NOT NULL,
    screen_on INTEGER NOT NULL,
    in_call INTEGER NOT NULL,
    idle INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS devices (
    push_token TEXT PRIMARY KEY,
    platform TEXT NOT NULL,
    created REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS vault_nonces (
    nonce TEXT PRIMARY KEY,
    kind TEXT NOT NULL,            -- challenge | token
    expires REAL NOT NULL,
    used INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS usage (
    day TEXT NOT NULL,
    backend TEXT NOT NULL,
    model TEXT NOT NULL,
    calls INTEGER NOT NULL DEFAULT 0,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, backend, model)
);
"""


class Database:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.executescript(SCHEMA)

    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, params)

    def query(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: tuple | dict = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(sql, params).fetchone()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    def get_kv(self, key: str, default: str | None = None) -> str | None:
        row = self.one("SELECT value FROM kv WHERE key=?", (key,))
        return row["value"] if row else default

    def set_kv(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO kv(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )

    def backup(self, dest: Path | str) -> Path:
        """Consistent copy of the live database (content stays encrypted)."""
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        target = sqlite3.connect(str(dest))
        with self._lock:
            self._conn.backup(target)
        target.close()
        return dest

    def close(self) -> None:
        with self._lock:
            self._conn.close()
