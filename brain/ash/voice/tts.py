"""Text-to-speech with Piper, if a voice is configured. Otherwise clients use on-device TTS."""

from __future__ import annotations

import asyncio
import shutil


class TTS:
    def __init__(self, binary: str, voice: str):
        self.binary = binary
        self.voice = voice

    @property
    def available(self) -> bool:
        return bool(self.voice) and shutil.which(self.binary) is not None

    async def speak(self, text: str) -> bytes:
        if not self.available:
            raise RuntimeError("server TTS isn't configured (ASH_PIPER_VOICE)")
        proc = await asyncio.create_subprocess_exec(
            self.binary, "--model", self.voice, "--output_file", "-",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(text.encode()), timeout=60)
        if proc.returncode != 0:
            raise RuntimeError(f"piper failed: {err.decode()[:200]}")
        return out
