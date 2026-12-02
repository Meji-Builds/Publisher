"""The orchestrator loop: one turn of conversation, with memory context and tool calls."""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .mood import GUIDANCE, detect_mood
from .router import NoBackend, PrivacyBlocked, RouteRequest
from .timeutil import describe_now, fmt
from .tools.base import ToolContext

if TYPE_CHECKING:
    from .app import Ash

log = logging.getLogger(__name__)

_FORGET = re.compile(r"^\s*(?:hey\s+)?(?:ash[,.!]?\s+)?(?:please\s+)?forget\s+(?:that|it|this)\s*(?:please)?[.!]?\s*$", re.I)
_PRIVATE = re.compile(r"^\s*(?:ash[,.!]?\s+)?(?:please\s+)?keep\s+(?:that|it|this)\s+(?:private|secret|"
                      r"between us)\s*(?:please)?[.!]?\s*$", re.I)


@dataclass
class Reply:
    text: str
    session: str
    mood: str = "neutral"
    actions: list[dict[str, Any]] = field(default_factory=list)
    speak: bool = False
    backend: str | None = None
    interim_cloud: bool = False
    tools_used: list[str] = field(default_factory=list)

    def public(self) -> dict[str, Any]:
        return self.__dict__.copy()


class Orchestrator:
    def __init__(self, ash: "Ash"):
        self.ash = ash
        self._prompt_cache: tuple[float, str] | None = None

    # ------------------------------------------------------------ prompt
    def personality(self) -> str:
        path = self.ash.settings.prompts_dir / "personality.md"
        mtime = path.stat().st_mtime if path.exists() else 0
        if not self._prompt_cache or self._prompt_cache[0] != mtime:
            text = path.read_text() if path.exists() else "You are ASH, a calm, sharp personal assistant."
            self._prompt_cache = (mtime, text)
        return self._prompt_cache[1]

    def memory_context(self, text: str) -> str:
        mem = self.ash.memory
        tz = self.ash.tz
        lines: list[str] = []
        seen: set[str] = set()
        for rec in mem.search(text, k=6):
            seen.add(rec.id)
            lines.append(f"- [{rec.id}] {rec.text(tz)}")
        soon = time.time() + 2 * 86400
        for rec in mem.list_records("commitment", status="open"):
            if rec.id not in seen and rec.due_ts and rec.due_ts <= soon:
                lines.append(f"- [{rec.id}] {rec.text(tz)}")
            if len(lines) >= 12:
                break
        return "\n".join(lines)

    def system_prompt(self, mood: str, context: str, source: str) -> str:
        parts = [self.personality(), f"\n## Now\n{describe_now(self.ash.tz)}"]
        if GUIDANCE.get(mood):
            parts.append(f"\n## Mood\n{GUIDANCE[mood]}")
        if source in ("active", "passive"):
            parts.append("\nThis came in by voice: it may contain transcription mistakes. Keep replies speakable.")
        if context:
            parts.append(f"\n## Relevant memory (ids in brackets)\n{context}")
        return "\n".join(parts)

    # -------------------------------------------------------------- turn
    async def turn(self, text: str, session_id: str = "default", source: str = "typed",
                   mood_hint: str | None = None, speak: bool | None = None) -> Reply:
        ash = self.ash
        sess = ash.sessions.get(session_id)
        line = ash.memory.append(text, session_id, source, "owner")
        sess.advance(line.id)
        mood = detect_mood(text, mood_hint)
        speak = (source == "active") if speak is None else speak
        ctx = ToolContext(ash, sess)

        # Fast paths: never let the model misinterpret these.
        if _FORGET.match(text):
            return await self._direct(ctx, line.id, "forget", {"target": "last"}, mood, speak)
        if _PRIVATE.match(text):
            return await self._direct(ctx, line.id, "keep_private", {}, mood, speak)

        context = self.memory_context(text)
        req = RouteRequest(purpose="chat", source=source, touches_memory=bool(context))
        messages: list[dict[str, Any]] = [{"role": "system", "content": self.system_prompt(mood, context, source)}]
        messages += sess.history[-ash.settings.history_turns * 2:]
        messages.append({"role": "user", "content": text})

        reply = Reply(text="", session=session_id, mood=mood, speak=speak)
        wrote_memory = False
        tools = ash.tools.specs()
        try:
            for _ in range(ash.settings.max_tool_rounds):
                result = await ash.router.complete(req, messages, tools=tools)
                reply.backend = result.backend
                if ash.router.interim_cloud and req.touches_memory and result.backend == "groq":
                    reply.interim_cloud = True
                calls = result.tool_calls
                if not calls:
                    reply.text = result.content.strip()
                    break
                messages.append({"role": "assistant", "content": result.message.get("content") or "",
                                 "tool_calls": calls})
                for call in calls:
                    fn = call.get("function", {})
                    name = fn.get("name", "")
                    tr = await ash.tools.call(name, fn.get("arguments", "{}"), ctx)
                    reply.tools_used.append(name)
                    tool = ash.tools.get(name)
                    if tool and tool.touches_memory:
                        req.touches_memory = True
                    if tr.action:
                        reply.actions.append(tr.action)
                    if tr.ref:
                        sess.last_item = tr.ref
                    wrote_memory |= tr.wrote_memory
                    messages.append({"role": "tool", "tool_call_id": call.get("id", name),
                                     "content": json.dumps(tr.content, ensure_ascii=False, default=str)})
            else:
                reply.text = "That took more steps than I'm allowed. Try asking a simpler way."
        except PrivacyBlocked as exc:
            reply.text = f"I can't do that right now: {exc}"
        except NoBackend as exc:
            log.error("no backend: %s", exc)
            reply.text = "I can't reach my models right now. Your words are saved; I'll catch up."

        if not reply.text:
            reply.text = "Done." if reply.tools_used else "…"
        if wrote_memory:
            ash.memory.mark_extracted([line.id])
        self._finish(sess, text, reply)
        return reply

    async def _direct(self, ctx: ToolContext, line_id: int, tool: str, args: dict, mood: str, speak: bool) -> Reply:
        ash = self.ash
        tr = await ash.tools.call(tool, args, ctx)
        ash.memory.mark_extracted([line_id])
        # The command itself ("forget that") carries no information worth keeping.
        ash.memory.forget(f"buffer:{line_id}")
        c = tr.content if isinstance(tr.content, dict) else {}
        if tool == "forget":
            if c.get("forgotten"):
                text = f"Forgotten: {c.get('what', 'that')}."
            elif c.get("error"):
                text = "Forget what, exactly? Nothing recent to forget."
            else:
                text = "That was already gone."
        else:
            text = "Locked away. Only you can open it." if c.get("vaulted") else \
                "Keep what private? Say it again with what you mean."
        reply = Reply(text=text, session=ctx.session.id, mood=mood, speak=speak, tools_used=[tool])
        ctx.session.follow_up_until = time.time() + ash.settings.follow_up_seconds
        ctx.session.add_exchange("(command)", text, ash.settings.history_turns)
        return reply

    def _finish(self, sess, text: str, reply: Reply) -> None:
        ash = self.ash
        ash.memory.append(reply.text, sess.id, "typed", "ash")
        sess.add_exchange(text, reply.text, ash.settings.history_turns)
        sess.follow_up_until = time.time() + ash.settings.follow_up_seconds
        ash.hub.publish({"type": "reply", "reply": reply.public()})

    # --------------------------------------------------------- briefing
    async def briefing(self) -> str:
        """Plain-text morning summary built without a model call (works offline)."""
        ash = self.ash
        now = time.time()
        open_ = ash.memory.list_records("commitment", status="open")
        today = [r for r in open_ if r.due_ts and r.due_ts <= now + 86400]
        overdue = [r for r in today if r.due_ts < now]
        parts = []
        if overdue:
            parts.append(f"{len(overdue)} overdue: " + "; ".join(r.data.get("what", "") for r in overdue[:3]))
        upcoming = [r for r in today if r not in overdue]
        if upcoming:
            parts.append("Next 24h: " + "; ".join(f"{r.data.get('what', '')} ({fmt(r.due_ts, ash.tz)})"
                                                  for r in upcoming[:4]))
        owed = [r for r in open_ if r.data.get("to") == "me"]
        if owed:
            parts.append(f"{len(owed)} promise(s) owed to you")
        return " · ".join(parts) or "Nothing due today. Enjoy it."
