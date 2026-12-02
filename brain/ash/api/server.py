"""HTTP + WebSocket API for the phone app and the PWA. Reach it only over Tailscale."""

from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import io
import logging
import time
import wave
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile, WebSocket, \
    WebSocketDisconnect
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..actions import ActionError
from ..app import Ash
from ..config import Settings, get_settings
from ..vault_auth import VaultAuthError
from ..voice.stt import STTUnavailable

log = logging.getLogger(__name__)
MAX_AUDIO_BYTES = 25 * 1024 * 1024


# ---------------------------------------------------------------- models
class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    session_id: str = "default"
    mood: str | None = None
    speak: bool | None = None


class HeardIn(BaseModel):
    text: str = Field(max_length=4000)
    session_id: str = "default"
    mode: str = "passive"
    wake: bool = False


class PcmIn(BaseModel):
    pcm_b64: str
    sample_rate: int = Field(default=16000, ge=8000, le=48000)
    mode: str = "passive"
    session_id: str = "android"
    wake: bool = False


class ConfirmIn(BaseModel):
    edits: dict[str, Any] | None = None


class ReportIn(BaseModel):
    ok: bool
    detail: str = ""


class ActivityIn(BaseModel):
    screen_on: bool
    in_call: bool = False
    idle: bool = True


class DeviceIn(BaseModel):
    push_token: str
    platform: str = "android"


class Contact(BaseModel):
    name: str
    phones: list[str] = []
    emails: list[str] = []


class UnlockIn(BaseModel):
    challenge: str
    proof: str


class VaultQueryIn(BaseModel):
    token: str
    query: str = ""


class ForgetIn(BaseModel):
    ref: str


class ReviewIn(BaseModel):
    keep: bool


class TTSIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


# ---------------------------------------------------------------- app
def create_app(settings: Settings | None = None, ash: Ash | None = None, *, run_scheduler: bool = True) -> FastAPI:
    settings = settings or (ash.settings if ash else get_settings())
    if not settings.api_token:
        raise RuntimeError("ASH_API_TOKEN is not set. Run `ash keygen`.")
    state: dict[str, Ash] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        state["ash"] = ash or Ash(settings)
        if run_scheduler:
            state["ash"].scheduler.start()
        yield
        await state["ash"].aclose()

    app = FastAPI(title="ASH brain", version="0.1.0", lifespan=lifespan)

    def get_ash() -> Ash:
        return state["ash"]

    def check_token(token: str | None) -> None:
        if not token or not hmac.compare_digest(token, settings.api_token):
            raise HTTPException(401, "bad or missing token")

    def auth(authorization: str | None = Header(default=None)) -> None:
        token = authorization.split(" ", 1)[1] if authorization and " " in authorization else None
        check_token(token)

    A = Depends(auth)

    # ------------------------------------------------------------ basics
    @app.get("/health")
    async def health():
        return {"ok": True, "ts": time.time()}

    @app.get("/status", dependencies=[A])
    async def status():
        return get_ash().status()

    # ------------------------------------------------------------ talking
    @app.post("/chat", dependencies=[A])
    async def chat(body: ChatIn):
        reply = await get_ash().orchestrator.turn(body.text, body.session_id, "typed", body.mood, body.speak)
        return reply.public()

    @app.post("/heard", dependencies=[A])
    async def heard(body: HeardIn):
        """Text already transcribed on the device (passive or active)."""
        return await get_ash().hear(body.text, body.session_id, body.mode, body.wake)

    @app.post("/audio", dependencies=[A])
    async def audio(file: UploadFile = File(...), mode: str = Form("active"), session_id: str = Form("default"),
                    wake: bool = Form(False), mood: str | None = Form(None)):
        data = await file.read()
        if len(data) > MAX_AUDIO_BYTES:
            raise HTTPException(413, "audio too large")
        if not data:
            raise HTTPException(400, "empty audio")
        ash = get_ash()
        try:
            text, how = await ash.stt.transcribe(data, file.filename or "audio.m4a", mode)
        except STTUnavailable as exc:
            raise HTTPException(503, f"speech-to-text unavailable: {exc}")
        out = await ash.hear(text, session_id, mode, wake, mood)
        out["stt"] = how
        return out

    @app.post("/audio/pcm", dependencies=[A])
    async def audio_pcm(body: PcmIn):
        """Raw 16-bit mono PCM (base64) from the phone's passive listener. Wrapped as WAV here."""
        try:
            pcm = base64.b64decode(body.pcm_b64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(400, "pcm_b64 is not valid base64")
        if not pcm or len(pcm) > MAX_AUDIO_BYTES:
            raise HTTPException(413 if pcm else 400, "audio empty or too large")
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(body.sample_rate)
            w.writeframes(pcm)
        ash = get_ash()
        try:
            text, how = await ash.stt.transcribe(buf.getvalue(), "segment.wav", body.mode)
        except STTUnavailable as exc:
            raise HTTPException(503, f"speech-to-text unavailable: {exc}")
        out = await ash.hear(text, body.session_id, body.mode, body.wake)
        out["stt"] = how
        return out

    @app.post("/tts", dependencies=[A])
    async def tts(body: TTSIn):
        ash = get_ash()
        if not ash.tts.available:
            raise HTTPException(501, "server TTS not configured; use on-device speech")
        return Response(await ash.tts.speak(body.text), media_type="audio/wav")

    # ------------------------------------------------------------ live events
    @app.websocket("/ws")
    async def ws(websocket: WebSocket, token: str = Query(default="")):
        if not token or not hmac.compare_digest(token, settings.api_token):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        hub = get_ash().hub
        q = hub.subscribe()
        try:
            await websocket.send_json({"type": "hello", "ts": time.time()})
            while True:
                try:
                    event = await asyncio.wait_for(q.get(), timeout=25)
                    await websocket.send_json(event)
                except asyncio.TimeoutError:
                    await websocket.send_json({"type": "ping", "ts": time.time()})
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            hub.unsubscribe(q)

    @app.get("/notifications", dependencies=[A])
    async def notifications(after: int = 0):
        return get_ash().notifier.since(after)

    @app.post("/devices", dependencies=[A])
    async def devices(body: DeviceIn):
        get_ash().notifier.register_device(body.push_token, body.platform)
        return {"ok": True}

    @app.post("/activity", dependencies=[A])
    async def activity(body: ActivityIn):
        ash = get_ash()
        ash.scheduler.record_activity(body.screen_on, body.in_call, body.idle)
        free, why = ash.scheduler.is_free()
        return {"free": free, "why": why}

    # ------------------------------------------------------------ confirm sheet
    @app.get("/actions/pending", dependencies=[A])
    async def actions_pending():
        return get_ash().actions.pending()

    @app.post("/actions/{aid}/confirm", dependencies=[A])
    async def actions_confirm(aid: str, body: ConfirmIn):
        try:
            return await get_ash().actions.confirm(aid, body.edits)
        except ActionError as exc:
            raise HTTPException(409, str(exc))

    @app.post("/actions/{aid}/cancel", dependencies=[A])
    async def actions_cancel(aid: str):
        try:
            return get_ash().actions.cancel(aid)
        except ActionError as exc:
            raise HTTPException(409, str(exc))

    @app.post("/actions/{aid}/report", dependencies=[A])
    async def actions_report(aid: str, body: ReportIn):
        try:
            return get_ash().actions.report(aid, body.ok, body.detail)
        except ActionError as exc:
            raise HTTPException(409, str(exc))

    # ------------------------------------------------------------ vault
    @app.post("/vault/challenge", dependencies=[A])
    async def vault_challenge():
        return {"challenge": get_ash().vault_auth.challenge()}

    @app.post("/vault/unlock", dependencies=[A])
    async def vault_unlock(body: UnlockIn):
        ash = get_ash()
        try:
            token = ash.vault_auth.unlock(body.challenge, body.proof)
        except VaultAuthError as exc:
            ash.audit.log("vault_unlock_failed", str(exc))
            raise HTTPException(403, str(exc))
        ash.audit.log("vault_unlock", "token issued")
        return {"token": token, "expires_in": 60}

    @app.post("/vault/query", dependencies=[A])
    async def vault_query(body: VaultQueryIn):
        ash = get_ash()
        try:
            ash.vault_auth.redeem(body.token)
        except VaultAuthError as exc:
            raise HTTPException(403, str(exc))
        items = ash.memory.vault_search(body.query, k=10)
        ash.audit.log("vault_read", f"{len(items)} items shown")
        return [{"id": e.id, "text": e.text, "said_by": e.said_by, "created": e.created} for e in items]

    # ------------------------------------------------------------ memory admin
    @app.get("/memory/{kind}", dependencies=[A])
    async def memory_list(kind: str, status: str | None = None):
        if kind not in {"person", "commitment", "event", "fact"}:
            raise HTTPException(404, "unknown kind")
        ash = get_ash()
        return [r.public(ash.tz) for r in ash.memory.list_records(kind, status)]

    @app.get("/memory-search", dependencies=[A])
    async def memory_search(q: str):
        ash = get_ash()
        return [r.public(ash.tz) for r in ash.memory.search(q, k=15)]

    @app.post("/forget", dependencies=[A])
    async def forget(body: ForgetIn):
        try:
            return get_ash().memory.forget(body.ref)
        except ValueError as exc:
            raise HTTPException(400, str(exc))

    @app.post("/commitments/{rid}/status/{status}", dependencies=[A])
    async def commitment_status(rid: str, status: str):
        if status not in {"done", "cancelled", "open"}:
            raise HTTPException(400, "bad status")
        ash = get_ash()
        rec = ash.memory.get_record(rid)
        if not rec or rec.kind != "commitment":
            raise HTTPException(404, "no such commitment")
        return ash.memory.update_record(rid, status=status).public(ash.tz)

    @app.post("/commitments/{rid}/snooze", dependencies=[A])
    async def commitment_snooze(rid: str, hours: float = 1.0):
        ash = get_ash()
        rec = ash.memory.get_record(rid)
        if not rec or rec.kind != "commitment":
            raise HTTPException(404, "no such commitment")
        new_due = max(rec.due_ts or time.time(), time.time()) + hours * 3600
        return ash.memory.update_record(rid, due_ts=new_due, notify_state="").public(ash.tz)

    @app.get("/review", dependencies=[A])
    async def review_list():
        ash = get_ash()
        return [p.public(ash.tz) for p in ash.memory.list_records("person") if p.review_state == "pending"]

    @app.post("/review/{rid}", dependencies=[A])
    async def review(rid: str, body: ReviewIn):
        ash = get_ash()
        rec = ash.memory.get_record(rid)
        if not rec or rec.kind != "person":
            raise HTTPException(404, "no such person")
        if body.keep:
            ash.memory.touch_person(rid)
            return {"kept": True}
        return {"kept": False, "removed": ash.memory.forget(rec.ref)}

    @app.post("/contacts", dependencies=[A])
    async def contacts(body: list[Contact]):
        """Sync phone contacts so ASH can resolve 'text Tunde'."""
        ash = get_ash()
        n = 0
        for c in body[:5000]:
            if not c.name.strip():
                continue
            existing = ash.memory.find_person(c.name)
            if not existing and not (c.phones or c.emails):
                continue
            rec = ash.memory.upsert_person(c.name, "contacts", phone=(c.phones or [None])[0],
                                           email=(c.emails or [None])[0])
            if not existing:
                # Contacts aren't "mentioned"; pin them so the 90-day review doesn't expire them.
                ash.memory.update_record(rec.id, data=rec.data | {"pinned": True, "from_contacts": True})
            n += 1
        return {"synced": n}

    @app.post("/extract", dependencies=[A])
    async def extract():
        return (await get_ash().extractor.run()).__dict__

    @app.get("/briefing", dependencies=[A])
    async def briefing():
        return {"text": await get_ash().orchestrator.briefing()}

    @app.get("/audit", dependencies=[A])
    async def audit(kind: str | None = None, limit: int = 100):
        return get_ash().audit.recent(limit, kind)

    @app.get("/usage", dependencies=[A])
    async def usage():
        return get_ash().audit.usage_report()

    @app.post("/ingest", dependencies=[A])
    async def ingest(body: list[HeardIn]):
        """Bulk-load transcript lines (for testing memory without a phone)."""
        ash = get_ash()
        for line in body:
            ash.memory.append(line.text, line.session_id, "passive", "heard")
        return {"ingested": len(body)}

    # ------------------------------------------------------------ PWA
    if settings.web_dir.exists():
        app.mount("/app", StaticFiles(directory=settings.web_dir, html=True), name="app")

        @app.get("/")
        async def root():
            return RedirectResponse("/app/")

    return app
