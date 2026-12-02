"""Actions that need Meji's OK (or a device) before they happen: the confirm sheet.

Lifecycle: pending -> confirmed -> done | failed, or pending -> cancelled.
- send_email runs on the brain once confirmed.
- send_sms and whatsapp run on the phone: the brain publishes a device_action event,
  and the phone reports back with /actions/{id}/done.
"""

from __future__ import annotations

import time
import uuid
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from .memory.crypto import Crypto
from .memory.db import Database
from .notify import EventHub

if TYPE_CHECKING:
    from .integrations.gmail import Gmail

EXPIRY_SECONDS = 15 * 60
EDITABLE = {"to", "to_name", "body", "subject", "number", "email"}


class ActionError(RuntimeError):
    pass


class Actions:
    def __init__(self, db: Database, crypto: Crypto, hub: EventHub, gmail: "Gmail | None" = None):
        self.db = db
        self.crypto = crypto
        self.hub = hub
        self.gmail = gmail

    def _out(self, row) -> dict[str, Any]:
        return {"id": row["id"], "kind": row["kind"], "status": row["status"],
                "payload": self.crypto.decrypt_json(row["payload_enc"]), "session": row["session"],
                "result": row["result"], "created": row["created"]}

    def create(self, kind: str, payload: dict[str, Any], session: str | None, status: str = "pending") -> dict:
        aid = f"act_{uuid.uuid4().hex[:12]}"
        now = time.time()
        self.db.execute(
            "INSERT INTO actions(id, kind, payload_enc, status, session, created, updated) VALUES (?,?,?,?,?,?,?)",
            (aid, kind, self.crypto.encrypt_json(payload), status, session, now, now))
        action = self.get(aid)
        self.hub.publish({"type": "action", "action": action})
        return action

    def get(self, aid: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM actions WHERE id=?", (aid,))
        if not row:
            raise ActionError("no such action")
        return self._out(row)

    def pending(self) -> list[dict[str, Any]]:
        cutoff = time.time() - EXPIRY_SECONDS
        self.db.execute("UPDATE actions SET status='cancelled', result='expired' WHERE status='pending' AND created<?",
                        (cutoff,))
        return [self._out(r) for r in self.db.query("SELECT * FROM actions WHERE status='pending' ORDER BY created")]

    def _set(self, aid: str, status: str, result: str | None = None, payload: dict | None = None) -> dict:
        if payload is not None:
            self.db.execute("UPDATE actions SET status=?, result=?, payload_enc=?, updated=? WHERE id=?",
                            (status, result, self.crypto.encrypt_json(payload), time.time(), aid))
        else:
            self.db.execute("UPDATE actions SET status=?, result=?, updated=? WHERE id=?",
                            (status, result, time.time(), aid))
        action = self.get(aid)
        self.hub.publish({"type": "action", "action": action})
        return action

    async def confirm(self, aid: str, edits: dict[str, Any] | None = None) -> dict[str, Any]:
        action = self.get(aid)
        if action["status"] != "pending":
            raise ActionError(f"action is {action['status']}")
        if time.time() - action["created"] > EXPIRY_SECONDS:
            self._set(aid, "cancelled", "expired")
            raise ActionError("action expired; ask again")
        payload = dict(action["payload"])
        for k, v in (edits or {}).items():
            if k in EDITABLE:
                payload[k] = v

        kind = action["kind"]
        if kind == "send_email":
            if not self.gmail or not self.gmail.configured:
                return self._set(aid, "failed", "Gmail is not connected", payload)
            try:
                await self.gmail.send(payload["email"], payload.get("subject", ""), payload["body"])
            except Exception as exc:
                return self._set(aid, "failed", str(exc)[:200], payload)
            return self._set(aid, "done", "sent", payload)
        if kind == "send_sms":
            action = self._set(aid, "confirmed", None, payload)
            self.hub.publish({"type": "device_action", "action": action})
            return action
        if kind == "whatsapp":
            number = "".join(ch for ch in payload.get("number", "") if ch.isdigit())
            payload["url"] = f"https://wa.me/{number}?text={quote(payload['body'])}" if number else \
                f"https://wa.me/?text={quote(payload['body'])}"
            action = self._set(aid, "confirmed", None, payload)
            self.hub.publish({"type": "device_action", "action": action})
            return action
        raise ActionError(f"{kind} can't be confirmed here")

    def cancel(self, aid: str) -> dict[str, Any]:
        action = self.get(aid)
        if action["status"] not in {"pending", "confirmed"}:
            raise ActionError(f"action is {action['status']}")
        return self._set(aid, "cancelled", "cancelled by Meji")

    def report(self, aid: str, ok: bool, detail: str = "") -> dict[str, Any]:
        action = self.get(aid)
        if action["status"] != "confirmed" and action["kind"] != "vault_unlock":
            raise ActionError(f"action is {action['status']}")
        return self._set(aid, "done" if ok else "failed", detail[:200] or ("sent" if ok else "failed"))
