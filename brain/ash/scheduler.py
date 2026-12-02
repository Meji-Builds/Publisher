"""The proactivity scheduler: reminders before things are due, nudges when Meji is free,
the morning briefing, and housekeeping (7-day buffer purge, 90-day people review).

Notifications never include vault items: the vault is a separate table and is never read here.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from typing import TYPE_CHECKING

from .timeutil import fmt, human_delta, local_now

if TYPE_CHECKING:
    from .app import Ash

log = logging.getLogger(__name__)

LEAD, FREE, DUE = "lead", "free", "due"
ACTIVITY_FRESH_SECONDS = 10 * 60


class Scheduler:
    def __init__(self, ash: "Ash"):
        self.ash = ash
        self._task: asyncio.Task | None = None
        self._last_extract = 0.0

    # ------------------------------------------------------------ busy detection
    def is_free(self, now: float | None = None) -> tuple[bool, str]:
        """Free = the buffer has been quiet for N minutes, and (if the phone reports)
        the screen is on, idle, and Meji isn't in a call."""
        now = now or time.time()
        s = self.ash.settings
        last = self.ash.memory.last_activity_ts()
        if last and now - last < s.quiet_minutes * 60:
            return False, "talking"
        row = self.ash.db.one("SELECT * FROM activity ORDER BY ts DESC LIMIT 1")
        if row and now - row["ts"] < ACTIVITY_FRESH_SECONDS:
            if row["in_call"]:
                return False, "in a call"
            if not row["screen_on"]:
                return False, "phone idle (screen off)"
            if not row["idle"]:
                return False, "busy on phone"
            return True, "quiet and browsing"
        # No recent phone report: conversation quiet is the only signal.
        return True, "quiet"

    def record_activity(self, screen_on: bool, in_call: bool, idle: bool) -> None:
        self.ash.db.execute("INSERT INTO activity(ts, screen_on, in_call, idle) VALUES (?,?,?,?)",
                            (time.time(), int(screen_on), int(in_call), int(idle)))
        self.ash.db.execute("DELETE FROM activity WHERE ts < ?", (time.time() - 86400,))

    # ------------------------------------------------------------ commitments
    def _title(self, rec) -> str:
        owner = rec.data.get("owner")
        if owner == "me":
            return "Reminder" if rec.data.get("kind") == "reminder" else "Your promise"
        if rec.data.get("to") == "me":
            return f"{owner} owes you"
        return "Heads up"

    def _body(self, rec, stage: str) -> str:
        tz = self.ash.tz
        what = rec.data.get("what", "")
        to = rec.data.get("to")
        suffix = f" (to {to})" if to and to != "me" else ""
        if stage == DUE:
            return f"Due now: {what}{suffix}"
        return f"{what}{suffix}: due {fmt(rec.due_ts, tz)} ({human_delta(rec.due_ts)})"

    async def check_commitments(self, now: float | None = None) -> list[dict]:
        now = now or time.time()
        s = self.ash.settings
        sent = []
        free, _ = self.is_free(now)
        for rec in self.ash.memory.list_records("commitment", status="open"):
            if not rec.due_ts:
                continue
            state = set(rec.notify_state)
            stage = None
            if now >= rec.due_ts and DUE not in state:
                stage = DUE
                state |= {DUE, LEAD, FREE}
            elif now >= rec.due_ts - s.remind_lead_hours * 3600 and LEAD not in state and now < rec.due_ts:
                stage = LEAD
                state |= {LEAD, FREE}
            elif (free and FREE not in state and LEAD not in state
                  and now >= rec.due_ts - s.free_nudge_window_hours * 3600):
                stage = FREE
                state.add(FREE)
            if stage:
                note = await self.ash.notifier.send(f"commitment_{stage}", self._title(rec),
                                                    self._body(rec, stage), ref=rec.ref)
                self.ash.memory.update_record(rec.id, notify_state=state)
                sent.append(note)
        return sent

    # ------------------------------------------------------------ housekeeping
    def purge(self) -> int:
        n = self.ash.memory.purge_buffer(self.ash.settings.buffer_days)
        if n:
            self.ash.audit.log("buffer_purge", f"deleted {n} lines older than {self.ash.settings.buffer_days} days")
        return n

    async def review_people(self, now: float | None = None) -> dict[str, int]:
        """Flag people not mentioned for N days; expire flags left unreviewed past the grace period."""
        now = now or time.time()
        s = self.ash.settings
        flagged = expired = 0
        for p in self.ash.memory.list_records("person"):
            if p.data.get("pinned"):
                continue
            last = p.last_mentioned or p.created
            if p.review_state == "pending":
                if p.review_since and now - p.review_since > s.person_review_grace_days * 86400:
                    self.ash.memory.forget(p.ref)
                    expired += 1
            elif now - last > s.person_review_days * 86400:
                self.ash.memory.update_record(p.id, review_state="pending", review_since=now)
                flagged += 1
        if flagged:
            await self.ash.notifier.send(
                "people_review", "People to review",
                f"{flagged} people haven't come up in {s.person_review_days} days. Keep or drop them in the "
                f"app, or they'll be deleted in {s.person_review_grace_days} days.")
        if expired:
            self.ash.audit.log("people_expired", f"expired {expired} unreviewed people")
        return {"flagged": flagged, "expired": expired}

    async def maybe_briefing(self, now_local: datetime | None = None) -> dict | None:
        s = self.ash.settings
        if not s.briefing_time:
            return None
        now_local = now_local or local_now(self.ash.tz)
        h, m = (int(x) for x in s.briefing_time.split(":"))
        minutes = now_local.hour * 60 + now_local.minute - (h * 60 + m)
        if not 0 <= minutes <= 180:  # only in the 3 hours after briefing time; no "good morning" at night
            return None
        today = now_local.date().isoformat()
        if self.ash.db.get_kv("briefing_day") == today:
            return None
        self.ash.db.set_kv("briefing_day", today)
        return await self.ash.notifier.send("briefing", "Good morning", await self.ash.orchestrator.briefing())

    def backup(self, keep: int | None = None):
        """Daily copy of the database into data_dir/backups, keeping the last `keep`.

        Note: buffer lines older than 7 days are deleted from the live database, but may survive
        in a backup for up to `keep` more days. Backups need ASH_MASTER_KEY to read.
        """
        keep = keep or self.ash.settings.backup_keep or 7
        folder = self.ash.settings.data_dir / "backups"
        dest = self.ash.db.backup(folder / f"ash-{datetime.now(self.ash.tz):%Y%m%d-%H%M}.db")
        for old in sorted(folder.glob("ash-*.db"))[:-keep]:
            old.unlink()
        return dest

    # ------------------------------------------------------------ loop
    async def tick(self) -> dict:
        out: dict = {}
        out["purged"] = self.purge()
        out["notified"] = len(await self.check_commitments())
        out["briefing"] = bool(await self.maybe_briefing())
        if time.time() - self._last_extract >= self.ash.settings.extractor_interval_seconds:
            self._last_extract = time.time()
            r = await self.ash.extractor.run()
            out["extracted_lines"] = r.lines
        last_backup = float(self.ash.db.get_kv("backup_ts", "0"))
        if self.ash.settings.backup_keep > 0 and time.time() - last_backup > 86400:
            self.ash.db.set_kv("backup_ts", time.time())
            out["backup"] = str(self.backup())
        last_review = float(self.ash.db.get_kv("people_review_ts", "0"))
        if time.time() - last_review > 86400:
            self.ash.db.set_kv("people_review_ts", time.time())
            out["review"] = await self.review_people()
        return out

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("scheduler tick failed")
            await asyncio.sleep(self.ash.settings.scheduler_interval_seconds)

    def start(self) -> None:
        if not self._task:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
