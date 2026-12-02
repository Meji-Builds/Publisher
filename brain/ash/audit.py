"""Audit log and model usage counters. The audit log never stores message content."""

from __future__ import annotations

import time
from datetime import date

from .memory.db import Database


class Audit:
    def __init__(self, db: Database):
        self.db = db

    def log(self, kind: str, detail: str) -> None:
        self.db.execute("INSERT INTO audit(ts, kind, detail) VALUES (?,?,?)", (time.time(), kind, detail[:500]))

    def recent(self, limit: int = 100, kind: str | None = None) -> list[dict]:
        if kind:
            rows = self.db.query("SELECT * FROM audit WHERE kind=? ORDER BY id DESC LIMIT ?", (kind, limit))
        else:
            rows = self.db.query("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    def count(self, kind: str, since: float = 0) -> int:
        return self.db.one("SELECT COUNT(*) c FROM audit WHERE kind=? AND ts>=?", (kind, since))["c"]

    def usage(self, backend: str, model: str, prompt_tokens: int, completion_tokens: int) -> None:
        self.db.execute(
            """INSERT INTO usage(day, backend, model, calls, prompt_tokens, completion_tokens)
               VALUES (?,?,?,1,?,?)
               ON CONFLICT(day, backend, model) DO UPDATE SET calls=calls+1,
               prompt_tokens=prompt_tokens+excluded.prompt_tokens,
               completion_tokens=completion_tokens+excluded.completion_tokens""",
            (date.today().isoformat(), backend, model, prompt_tokens, completion_tokens),
        )

    def usage_report(self, days: int = 7) -> list[dict]:
        rows = self.db.query("SELECT * FROM usage ORDER BY day DESC, backend LIMIT ?", (days * 10,))
        return [dict(r) for r in rows]
