"""One OpenAI-compatible client for both backends. Only the base URL, key and model change."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

log = logging.getLogger(__name__)


class BackendError(RuntimeError):
    """The backend failed in a way worth falling back from (offline, rate limited, 5xx)."""

    def __init__(self, backend: str, message: str, *, rate_limited: bool = False):
        super().__init__(f"{backend}: {message}")
        self.backend = backend
        self.rate_limited = rate_limited


@dataclass
class Backend:
    name: str                     # "groq" | "ollama"
    base_url: str
    model: str
    api_key: str = ""
    fast_model: str | None = None
    is_local: bool = False

    # health
    down_until: float = 0.0
    last_latency: float = 0.0

    @property
    def available(self) -> bool:
        return time.time() >= self.down_until

    def mark_down(self, seconds: float) -> None:
        self.down_until = time.time() + seconds


@dataclass
class ChatResult:
    message: dict[str, Any]
    backend: str
    model: str
    latency: float
    usage: dict[str, int] = field(default_factory=dict)

    @property
    def content(self) -> str:
        return self.message.get("content") or ""

    @property
    def tool_calls(self) -> list[dict[str, Any]]:
        return self.message.get("tool_calls") or []


class LLMClient:
    def __init__(self, timeout: float = 60.0, transport: httpx.AsyncBaseTransport | None = None):
        self._http = httpx.AsyncClient(timeout=timeout, transport=transport)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def chat(self, backend: Backend, messages: list[dict[str, Any]], *,
                   tools: list[dict[str, Any]] | None = None, model: str | None = None,
                   temperature: float = 0.4, json_mode: bool = False, max_tokens: int | None = None,
                   retries: int = 1) -> ChatResult:
        model = model or backend.model
        body: dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if max_tokens:
            body["max_tokens"] = max_tokens
        headers = {"Content-Type": "application/json"}
        if backend.api_key:
            headers["Authorization"] = f"Bearer {backend.api_key}"

        attempt = 0
        while True:
            start = time.monotonic()
            try:
                resp = await self._http.post(f"{backend.base_url.rstrip('/')}/chat/completions",
                                             json=body, headers=headers)
            except httpx.HTTPError as exc:
                backend.mark_down(30)
                raise BackendError(backend.name, f"unreachable ({exc.__class__.__name__})") from exc
            latency = time.monotonic() - start

            if resp.status_code == 429:
                retry_after = _retry_after(resp)
                if attempt < retries and retry_after <= 5:
                    attempt += 1
                    await asyncio.sleep(retry_after)
                    continue
                backend.mark_down(max(retry_after, 10))
                raise BackendError(backend.name, "rate limited", rate_limited=True)
            if resp.status_code >= 500:
                if attempt < retries:
                    attempt += 1
                    await asyncio.sleep(1)
                    continue
                backend.mark_down(30)
                raise BackendError(backend.name, f"server error {resp.status_code}")
            if resp.status_code >= 400:
                # Client errors are bugs or bad config; don't hide them behind a fallback.
                raise RuntimeError(f"{backend.name} rejected the request ({resp.status_code}): {resp.text[:300]}")

            data = resp.json()
            backend.last_latency = latency
            msg = data["choices"][0]["message"]
            return ChatResult(message=msg, backend=backend.name, model=model, latency=latency,
                              usage=data.get("usage") or {})

    async def transcribe(self, backend: Backend, audio: bytes, filename: str, model: str,
                         prompt: str | None = None) -> str:
        headers = {"Authorization": f"Bearer {backend.api_key}"} if backend.api_key else {}
        data = {"model": model, "language": "en", "response_format": "json"}
        if prompt:
            data["prompt"] = prompt
        try:
            resp = await self._http.post(f"{backend.base_url.rstrip('/')}/audio/transcriptions",
                                         headers=headers, data=data, files={"file": (filename, audio)})
        except httpx.HTTPError as exc:
            raise BackendError(backend.name, f"unreachable ({exc.__class__.__name__})") from exc
        if resp.status_code == 429:
            raise BackendError(backend.name, "rate limited", rate_limited=True)
        if resp.status_code >= 500:
            raise BackendError(backend.name, f"server error {resp.status_code}")
        if resp.status_code >= 400:
            raise RuntimeError(f"{backend.name} transcription failed ({resp.status_code}): {resp.text[:300]}")
        return (resp.json().get("text") or "").strip()


def _retry_after(resp: httpx.Response) -> float:
    try:
        return float(resp.headers.get("retry-after", "10"))
    except ValueError:
        return 10.0
