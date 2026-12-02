"""Speech-to-text. Active mode: Groq Whisper (fast), local fallback.
Passive mode: local faster-whisper; in interim cloud mode Groq is allowed and each use is logged.
"""

from __future__ import annotations

import asyncio
import logging
import tempfile
from typing import TYPE_CHECKING

from ..llm.client import BackendError

if TYPE_CHECKING:
    from ..app import Ash

log = logging.getLogger(__name__)


class STTUnavailable(RuntimeError):
    pass


class STT:
    def __init__(self, ash: "Ash"):
        self.ash = ash
        self._local_model = None
        self._local_failed = False

    @property
    def local_available(self) -> bool:
        if self._local_failed:
            return False
        try:
            import faster_whisper  # noqa: F401
            return True
        except ImportError:
            return False

    def _local(self, audio: bytes, suffix: str) -> str:
        from faster_whisper import WhisperModel  # type: ignore

        if self._local_model is None:
            self._local_model = WhisperModel(self.ash.settings.local_whisper_model, device="auto",
                                             compute_type="int8")
        with tempfile.NamedTemporaryFile(suffix=suffix) as f:
            f.write(audio)
            f.flush()
            segments, _ = self._local_model.transcribe(f.name, language="en", vad_filter=True)
            return " ".join(s.text.strip() for s in segments).strip()

    async def _groq(self, audio: bytes, filename: str) -> str:
        groq = self.ash.router.groq
        if not groq:
            raise STTUnavailable("Groq isn't configured")
        return await self.ash.llm.transcribe(groq, audio, filename, self.ash.settings.groq_stt_model,
                                             prompt=f"ASH, {self.ash.settings.owner_name}.")

    async def transcribe(self, audio: bytes, filename: str = "audio.m4a", mode: str = "active") -> tuple[str, str]:
        suffix = "." + filename.rsplit(".", 1)[-1] if "." in filename else ".wav"
        order: list[str]
        if mode == "passive":
            order = ["local"] + (["groq"] if self.ash.settings.interim_cloud else [])
        else:
            order = ["groq", "local"]
        errors = []
        for how in order:
            try:
                if how == "local":
                    if not self.local_available:
                        continue
                    text = await asyncio.to_thread(self._local, audio, suffix)
                else:
                    text = await self._groq(audio, filename)
                    if mode == "passive":
                        self.ash.audit.log("interim_cloud", "purpose=stt source=passive backend=groq")
                return text, how
            except (BackendError, STTUnavailable) as exc:
                errors.append(str(exc))
            except Exception as exc:  # local model load failures etc.
                log.exception("stt %s failed", how)
                if how == "local":
                    self._local_failed = True
                errors.append(f"{how}: {exc}")
        raise STTUnavailable("; ".join(errors) or "no speech-to-text backend available for this mode")
