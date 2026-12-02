"""Addressee check: in passive mode, was this sentence aimed at ASH?

Rules first. Only when the rules can't decide, a small model call. If still unsure: stay quiet.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..router import NoBackend, PrivacyBlocked, RouteRequest

if TYPE_CHECKING:
    from ..app import Ash
    from ..sessions import Session

_VOCATIVE = re.compile(r"(^\s*(hey|ok|okay|yo)?\s*,?\s*ash\b)|(\b,\s*ash\s*[?.!]?\s*$)|(\bash\s*,)", re.I)
# Things people say *to ASH* specifically.
_COMMANDS = re.compile(r"^\s*(remind me|remember (that|this)|forget (that|it)|keep (that|it) private|"
                       r"what did (he|she|they) say|what do i have|search for|text |message |email )", re.I)
_TO_OTHERS = re.compile(r"^\s*(hey|hi|hello|yo)?\s*,?\s*[A-Z][a-z]+\s*,", re.U)


@dataclass
class Verdict:
    to_ash: bool
    reason: str


class AddresseeCheck:
    def __init__(self, ash: "Ash"):
        self.ash = ash

    def rules(self, text: str, session: "Session", wake: bool) -> Verdict | None:
        if wake:
            return Verdict(True, "wake word")
        if _VOCATIVE.search(text):
            return Verdict(True, "called by name")
        m = _TO_OTHERS.match(text)
        if m and "ash" not in m.group(0).lower():
            return Verdict(False, "addressed to someone else")
        if session.in_follow_up():
            return Verdict(True, "follow-up window")
        if _COMMANDS.match(text):
            return None  # sounds like a command, but could be to anyone: ask the model
        return Verdict(False, "no sign it was for ASH")

    async def check(self, text: str, session: "Session", wake: bool = False) -> Verdict:
        v = self.rules(text, session, wake)
        if v is not None:
            return v
        prompt = ("ASH is a voice assistant overhearing a conversation. Was this sentence spoken TO ASH "
                  "(an instruction or question for the assistant), not to another person? "
                  'Answer JSON {"to_ash": true|false, "confidence": 0..1}.\n\n'
                  f"Recent: {[m['content'] for m in session.history[-2:]]}\nSentence: {text!r}")
        try:
            res = await self.ash.router.complete(
                RouteRequest(purpose="addressee", source="passive", fast=True),
                [{"role": "user", "content": prompt}], json_mode=True, temperature=0, max_tokens=40)
            data = json.loads(res.content)
            if data.get("to_ash") and float(data.get("confidence", 0)) >= 0.8:
                return Verdict(True, "model")
            return Verdict(False, "model unsure or no")
        except (NoBackend, PrivacyBlocked, ValueError, TypeError):
            return Verdict(False, "unsure; staying quiet")
