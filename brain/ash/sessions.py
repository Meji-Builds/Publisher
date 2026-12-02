"""Short-term conversation state per client session (kept in memory, not on disk)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Session:
    id: str
    history: list[dict[str, Any]] = field(default_factory=list)
    last_item: str | None = None            # "forget that" / "keep that private" target
    current_line: int | None = None         # buffer line of the current turn
    previous_owner_line: int | None = None  # what Meji said just before this turn
    follow_up_until: float = 0.0
    last_seen: float = field(default_factory=time.time)

    def advance(self, line_id: int) -> None:
        self.previous_owner_line = self.current_line
        self.current_line = line_id
        self.last_seen = time.time()

    def in_follow_up(self, now: float | None = None) -> bool:
        return (now or time.time()) <= self.follow_up_until

    def add_exchange(self, user: str, reply: str, keep: int) -> None:
        self.history.append({"role": "user", "content": user})
        self.history.append({"role": "assistant", "content": reply})
        if len(self.history) > keep * 2:
            self.history = self.history[-keep * 2:]


class Sessions:
    def __init__(self, idle_seconds: float = 6 * 3600):
        self._s: dict[str, Session] = {}
        self.idle_seconds = idle_seconds

    def get(self, sid: str) -> Session:
        self._gc()
        if sid not in self._s:
            self._s[sid] = Session(sid)
        return self._s[sid]

    def _gc(self) -> None:
        cutoff = time.time() - self.idle_seconds
        for sid in [k for k, v in self._s.items() if v.last_seen < cutoff]:
            del self._s[sid]
