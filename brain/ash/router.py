"""The router: decides whether a request runs locally or in the cloud, then runs it.

Rule zero: private data never goes to the cloud.
Interim cloud mode (ASH_INTERIM_CLOUD=true) is the one, logged exception to that rule.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum
from typing import Any

from .audit import Audit
from .llm.client import Backend, BackendError, ChatResult, LLMClient

log = logging.getLogger(__name__)

# Purposes that always involve private data.
PRIVATE_PURPOSES = {"extract", "addressee", "memory", "vault"}


class Route(str, Enum):
    LOCAL = "local"
    CLOUD = "cloud"


class PrivacyBlocked(RuntimeError):
    """A private request has nowhere it is allowed to run."""


class NoBackend(RuntimeError):
    pass


@dataclass
class RouteRequest:
    purpose: str = "chat"            # chat | extract | addressee | summarize | memory | vault
    source: str = "typed"            # typed | active | passive
    touches_memory: bool = False     # memory context, records or buffer are in the prompt
    touches_vault: bool = False
    mentions_people: bool = False
    fast: bool = False               # prefer the small/fast model


def classify(req: RouteRequest) -> Route:
    """Return LOCAL for anything private, CLOUD otherwise."""
    if req.touches_vault or req.touches_memory or req.mentions_people:
        return Route.LOCAL
    if req.source == "passive":
        return Route.LOCAL
    if req.purpose in PRIVATE_PURPOSES:
        return Route.LOCAL
    return Route.CLOUD


@dataclass
class Decision:
    route: Route
    backend: Backend
    interim_exception: bool


class Router:
    def __init__(self, client: LLMClient, audit: Audit, *, groq: Backend | None, ollama: Backend | None,
                 interim_cloud: bool, ollama_slow_seconds: float = 20.0):
        self.client = client
        self.audit = audit
        self.groq = groq
        self.ollama = ollama
        self.interim_cloud = interim_cloud
        self.ollama_slow_seconds = ollama_slow_seconds

    def candidates(self, req: RouteRequest) -> list[Decision]:
        route = classify(req)
        out: list[Decision] = []
        local_ok = self.ollama is not None and self.ollama.available
        cloud_ok = self.groq is not None and self.groq.available

        if route is Route.LOCAL:
            if local_ok:
                out.append(Decision(route, self.ollama, False))
            if self.interim_cloud and cloud_ok:
                out.append(Decision(route, self.groq, True))
            if not out:
                if self.ollama is None and not self.interim_cloud:
                    raise PrivacyBlocked(
                        "This request involves private data, there is no local model, "
                        "and interim cloud mode is off.")
        else:
            slow_local = local_ok and self.ollama.last_latency > self.ollama_slow_seconds
            if cloud_ok:
                out.append(Decision(route, self.groq, False))
            if local_ok:
                # Ollama is the fallback for non-private requests; demoted further if it's slow.
                out.append(Decision(route, self.ollama, False))
            if slow_local and len(out) == 2 and out[0].backend is self.ollama:
                out.reverse()
        return out

    async def complete(self, req: RouteRequest, messages: list[dict[str, Any]], **kwargs: Any) -> ChatResult:
        decisions = self.candidates(req)
        if not decisions:
            raise NoBackend("No model backend is available right now (check ASH_GROQ_API_KEY / Ollama).")
        last_err: Exception | None = None
        requested_model = kwargs.pop("model", None)
        for d in decisions:
            model = requested_model if d.backend is decisions[0].backend else None
            if req.fast and d.backend.fast_model:
                model = model or d.backend.fast_model
            try:
                result = await self.client.chat(d.backend, messages, model=model, **kwargs)
            except BackendError as exc:
                log.warning("backend failed, trying next: %s", exc)
                last_err = exc
                continue
            if d.interim_exception:
                self.audit.log("interim_cloud", f"purpose={req.purpose} source={req.source} backend={d.backend.name}")
            u = result.usage
            self.audit.usage(d.backend.name, result.model, u.get("prompt_tokens", 0), u.get("completion_tokens", 0))
            return result
        raise NoBackend(f"All backends failed: {last_err}")

    def status(self) -> dict[str, Any]:
        def b(x: Backend | None):
            if not x:
                return None
            return {"model": x.model, "available": x.available, "last_latency": round(x.last_latency, 2)}
        return {"groq": b(self.groq), "ollama": b(self.ollama), "interim_cloud": self.interim_cloud}
