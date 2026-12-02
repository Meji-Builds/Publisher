"""Wires every part of the brain together."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from .actions import Actions
from .audit import Audit
from .config import Settings
from .extractor import Extractor
from .integrations.brave import BraveSearch
from .integrations.gmail import Gmail
from .llm.client import Backend, LLMClient
from .memory.crypto import Crypto
from .memory.db import Database
from .memory.store import Memory
from .memory.vectors import make_index
from .notify import EventHub, Notifier
from .orchestrator import Orchestrator, Reply
from .router import Router
from .scheduler import Scheduler
from .sessions import Sessions
from .tools import memory_tools, messaging, web
from .tools.base import ToolRegistry
from .vault_auth import VaultAuth
from .voice.addressee import AddresseeCheck
from .voice.stt import STT
from .voice.tts import TTS

log = logging.getLogger(__name__)


class Ash:
    def __init__(self, settings: Settings, *, llm_transport: httpx.AsyncBaseTransport | None = None,
                 http: httpx.AsyncClient | None = None):
        self.settings = settings
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.db = Database(settings.db_path)
        self.crypto = Crypto(settings.master_key)
        self.memory = Memory(self.db, self.crypto, make_index(settings.vector_backend, settings.data_dir))
        self.audit = Audit(self.db)

        self.llm = LLMClient(settings.request_timeout, transport=llm_transport)
        groq = Backend("groq", settings.groq_base_url, settings.groq_model, settings.groq_api_key,
                       fast_model=settings.groq_fast_model) if settings.groq_api_key else None
        ollama = Backend("ollama", settings.ollama_base_url, settings.ollama_model, "ollama",
                         is_local=True) if settings.ollama_enabled else None
        self.router = Router(self.llm, self.audit, groq=groq, ollama=ollama,
                             interim_cloud=settings.interim_cloud, ollama_slow_seconds=settings.ollama_slow_seconds)

        self.http = http or httpx.AsyncClient(timeout=20)
        self.hub = EventHub()
        self.notifier = Notifier(self.db, self.crypto, self.hub, ntfy_url=settings.ntfy_url,
                                 expo_push=settings.expo_push_enabled, push_content=settings.push_content,
                                 http=self.http)
        self.gmail = Gmail(settings.gmail_client_id, settings.gmail_client_secret, settings.gmail_refresh_token,
                           settings.gmail_sender, http=self.http)
        self.brave = BraveSearch(settings.brave_api_key, http=self.http)
        self.actions = Actions(self.db, self.crypto, self.hub, self.gmail)

        self.tools = ToolRegistry()
        for module in (memory_tools, messaging, web):
            module.register(self.tools)

        self.sessions = Sessions()
        self.orchestrator = Orchestrator(self)
        self.extractor = Extractor(self)
        self.scheduler = Scheduler(self)
        self.vault_auth = VaultAuth(self.db, settings.vault_device_secret)
        self.stt = STT(self)
        self.tts = TTS(settings.piper_binary, settings.piper_voice)
        self.addressee = AddresseeCheck(self)

    @property
    def tz(self):
        return self.settings.tz

    async def hear(self, text: str, session_id: str = "default", mode: str = "active",
                   wake: bool = False, mood_hint: str | None = None) -> dict[str, Any]:
        """Entry point for anything spoken. Active: always answer. Passive: only if aimed at ASH."""
        text = text.strip()
        if not text:
            return {"heard": "", "replied": False, "reason": "silence"}
        if mode != "passive":
            reply = await self.orchestrator.turn(text, session_id, source="active", mood_hint=mood_hint)
            return {"heard": text, "replied": True, "reply": reply.public()}
        sess = self.sessions.get(session_id)
        verdict = await self.addressee.check(text, sess, wake=wake)
        if not verdict.to_ash:
            self.memory.append(text, session_id, "passive", "heard")
            return {"heard": text, "replied": False, "reason": verdict.reason}
        reply: Reply = await self.orchestrator.turn(text, session_id, source="passive", mood_hint=mood_hint,
                                                    speak=False)
        return {"heard": text, "replied": True, "reason": verdict.reason, "reply": reply.public()}

    def status(self) -> dict[str, Any]:
        s = self.settings
        return {
            "backends": self.router.status(),
            "memory": self.memory.stats(),
            "connected_clients": self.hub.connected,
            "integrations": {
                "brave": self.brave.configured, "gmail": self.gmail.configured,
                "vault_unlock": self.vault_auth.configured, "server_tts": self.tts.available,
                "local_stt": self.stt.local_available, "ntfy": bool(s.ntfy_url),
                "vector_search": type(self.memory.index).__name__,
            },
            "settings": {"timezone": s.timezone, "quiet_minutes": s.quiet_minutes,
                         "follow_up_seconds": s.follow_up_seconds, "buffer_days": s.buffer_days,
                         "interim_cloud": s.interim_cloud},
            "interim_exceptions_24h": self.audit.count("interim_cloud", since=time.time() - 86400),
            "free": self.scheduler.is_free(),
        }

    async def aclose(self) -> None:
        await self.scheduler.stop()
        await self.llm.aclose()
        await self.http.aclose()
        self.db.close()
