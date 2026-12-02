"""Notifications and the live event hub that connected clients listen on.

Delivery paths, in order of privacy:
1. Live WebSocket to the app (over Tailscale). The app shows a local notification.
2. Expo push / ntfy, for when the app isn't connected. By default these only carry a
   generic "ASH has a reminder" line; the app fetches the details over Tailscale.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx

from .memory.crypto import Crypto
from .memory.db import Database

log = logging.getLogger(__name__)


class EventHub:
    def __init__(self) -> None:
        self._queues: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._queues.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._queues.discard(q)

    @property
    def connected(self) -> int:
        return len(self._queues)

    def publish(self, event: dict[str, Any]) -> None:
        for q in list(self._queues):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass


class Notifier:
    def __init__(self, db: Database, crypto: Crypto, hub: EventHub, *, ntfy_url: str = "",
                 expo_push: bool = True, push_content: str = "generic", http: httpx.AsyncClient | None = None):
        self.db = db
        self.crypto = crypto
        self.hub = hub
        self.ntfy_url = ntfy_url
        self.expo_push = expo_push
        self.push_content = push_content
        self._http = http or httpx.AsyncClient(timeout=15)
        self.console = False

    async def send(self, kind: str, title: str, body: str, ref: str | None = None) -> dict[str, Any]:
        ts = time.time()
        cur = self.db.execute(
            "INSERT INTO notifications(ts, kind, title_enc, body_enc, ref) VALUES (?,?,?,?,?)",
            (ts, kind, self.crypto.encrypt(title), self.crypto.encrypt(body), ref),
        )
        note = {"id": cur.lastrowid, "ts": ts, "kind": kind, "title": title, "body": body, "ref": ref}
        self.hub.publish({"type": "notification", "notification": note})
        if self.console:
            print(f"\n🔔 {title}: {body}")
        if not self.hub.connected:
            await self._push_remote(note)
        return note

    async def _push_remote(self, note: dict[str, Any]) -> None:
        if self.push_content == "full":
            title, body = note["title"], note["body"]
        else:
            title, body = "ASH", "You have a reminder. Open ASH to see it."
        if self.expo_push:
            tokens = [r["push_token"] for r in self.db.query("SELECT push_token FROM devices")]
            if tokens:
                msgs = [{"to": t, "title": title, "body": body, "data": {"notification_id": note["id"]},
                         "priority": "high", "channelId": "reminders"} for t in tokens]
                try:
                    await self._http.post("https://exp.host/--/api/v2/push/send", json=msgs)
                except httpx.HTTPError as exc:
                    log.warning("expo push failed: %s", exc)
        if self.ntfy_url:
            try:
                await self._http.post(self.ntfy_url, content=body.encode(), headers={"Title": title})
            except httpx.HTTPError as exc:
                log.warning("ntfy failed: %s", exc)

    def since(self, after_id: int = 0, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM notifications WHERE id>? ORDER BY id LIMIT ?", (after_id, limit))
        return [{"id": r["id"], "ts": r["ts"], "kind": r["kind"], "title": self.crypto.decrypt(r["title_enc"]),
                 "body": self.crypto.decrypt(r["body_enc"]), "ref": r["ref"]} for r in rows]

    def register_device(self, push_token: str, platform: str) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO devices(push_token, platform, created) VALUES (?,?,?)",
            (push_token, platform, time.time()))
