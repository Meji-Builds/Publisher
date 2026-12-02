"""The memory extractor: reads new buffer text and pulls out people, promises, events,
facts and secrets. Every item is linked to the transcript line it came from.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .memory.store import BufferLine
from .memory.vectors import tokens
from .router import NoBackend, PrivacyBlocked, RouteRequest
from .timeutil import describe_now, fmt, parse_when

if TYPE_CHECKING:
    from .app import Ash

log = logging.getLogger(__name__)

SECRET_CUES = re.compile(
    r"\b(don'?t tell (anyone|anybody|nobody|a soul)|keep (this|it|that) (private|secret|between us|to yourself)|"
    r"between (you and me|us)|off the record|in confidence|confidential|promise you won'?t tell|"
    r"nobody (else )?knows|this stays (here|between us))\b", re.I)

PROMPT = """You read a transcript and extract what is worth remembering for {owner}.
Lines are numbered [id]. Speaker is "owner" ({owner}), "ash" (the assistant), or "heard" (overheard; may be {owner} or someone else).
Current time: {now}.

Return JSON with exactly these keys (empty lists when nothing applies):
{{
 "people": [{{"name": str, "relation": str, "details": [str], "phone": str, "email": str, "line": int}}],
 "commitments": [{{"owner": "me" | name, "to": "me" | name | "", "what": str, "due": ISO-8601 local or null, "line": int}}],
 "events": [{{"what": str, "when": ISO-8601 or null, "people": [str], "line": int}}],
 "facts": [{{"text": str, "about": name or "", "line": int}}],
 "secrets": [{{"lines": [int], "said_by": name or "me"}}]
}}

Rules:
- "me" means {owner}. Resolve relative dates ("Friday", "tomorrow at 5") against the current time.
- A commitment is a promise or task with a clear owner: "I'll send it Friday", "Tunde said he'd pay me back".
- Only real, specific information. No small talk, no guesses, no duplicates of the same thing.
- Secrets: anything confided ("don't tell anyone", "between us", private health/money/relationship matters
  someone shares in confidence). List the line ids that hold the secret itself. Do NOT also put secrets in other lists.
- Keep each text short and factual.

Transcript:
{transcript}
"""


@dataclass
class ExtractionResult:
    lines: int = 0
    people: int = 0
    commitments: int = 0
    events: int = 0
    facts: int = 0
    secrets: int = 0
    skipped_duplicates: int = 0
    errors: list[str] = field(default_factory=list)


def _similar(a: str, b: str) -> bool:
    ta, tb = set(tokens(a)), set(tokens(b))
    if not ta or not tb:
        return False
    return len(ta & tb) / len(ta | tb) >= 0.6


class Extractor:
    def __init__(self, ash: "Ash"):
        self.ash = ash

    def cue_secret_lines(self, lines: list[BufferLine]) -> set[int]:
        """Heuristic backstop: a secret cue vaults its own line and the line before it."""
        ids = [l.id for l in lines]
        out: set[int] = set()
        for i, l in enumerate(lines):
            if SECRET_CUES.search(l.text):
                out.add(l.id)
                if i > 0:
                    out.add(ids[i - 1])
        return out

    async def run(self, batch: int = 80) -> ExtractionResult:
        ash = self.ash
        res = ExtractionResult()
        lines = ash.memory.buffer_unextracted(limit=batch)
        if not lines:
            return res
        res.lines = len(lines)
        valid = {l.id for l in lines}

        secret_ids = self.cue_secret_lines(lines)
        data: dict[str, Any] = {}
        transcript = "\n".join(f"[{l.id}] ({fmt(l.ts, ash.tz)}) {l.speaker}: {l.text}" for l in lines)
        prompt = PROMPT.format(owner=ash.settings.owner_name, now=describe_now(ash.tz), transcript=transcript)
        try:
            result = await ash.router.complete(
                RouteRequest(purpose="extract", source="passive"),
                [{"role": "system", "content": "You output only valid JSON."}, {"role": "user", "content": prompt}],
                json_mode=True, temperature=0.1)
            data = _parse_json(result.content)
        except (NoBackend, PrivacyBlocked) as exc:
            # Leave lines unextracted so they're retried, but still protect secrets now.
            res.errors.append(str(exc))
            if secret_ids:
                res.secrets = len(ash.memory.vault_buffer_lines(sorted(secret_ids)))
            return res
        except ValueError as exc:
            res.errors.append(f"bad extractor output: {exc}")
            fails = int(ash.db.get_kv("extract_failures", "0")) + 1
            ash.db.set_kv("extract_failures", fails)
            if fails < 3:  # retry the same lines next round
                if secret_ids:
                    res.secrets = len(ash.memory.vault_buffer_lines(sorted(secret_ids)))
                return res
        ash.db.set_kv("extract_failures", 0)

        for s in data.get("secrets") or []:
            for lid in s.get("lines") or []:
                if isinstance(lid, int) and lid in valid:
                    secret_ids.add(lid)
        said_by = next((s.get("said_by", "") for s in data.get("secrets") or [] if s.get("said_by")), "")

        def src(item: dict) -> str | None:
            lid = item.get("line")
            if not isinstance(lid, int) or lid not in valid:
                lid = lines[-1].id
            if lid in secret_ids:
                return None  # never keep a copy of a secret outside the vault
            return f"buffer:{lid}"

        mem = ash.memory
        for p in data.get("people") or []:
            ref = src(p)
            name = (p.get("name") or "").strip()
            if not ref or not name or name.lower() in {"me", "i", ash.settings.owner_name.lower()}:
                continue
            mem.upsert_person(name, ref, relation=p.get("relation") or None, details=p.get("details") or [],
                              phone=p.get("phone") or None, email=p.get("email") or None)
            res.people += 1

        open_c = mem.list_records("commitment", status="open")
        for c in data.get("commitments") or []:
            ref = src(c)
            what = (c.get("what") or "").strip()
            if not ref or not what:
                continue
            owner = c.get("owner") or "me"
            if any(_similar(what, o.data.get("what", "")) and o.data.get("owner") == owner for o in open_c):
                res.skipped_duplicates += 1
                continue
            for name in (owner, c.get("to") or ""):
                if name and name != "me":
                    mem.upsert_person(name, ref)
            rec = mem.add_record("commitment", {"owner": owner, "to": c.get("to") or "", "what": what},
                                 ref, due_ts=parse_when(c.get("due"), ash.tz))
            open_c.append(rec)
            res.commitments += 1

        for e in data.get("events") or []:
            ref = src(e)
            if ref and e.get("what"):
                mem.add_record("event", {"what": e["what"], "when": e.get("when") or "",
                                         "people": e.get("people") or []}, ref)
                res.events += 1

        facts = mem.list_records("fact")
        for f in data.get("facts") or []:
            ref = src(f)
            text = (f.get("text") or "").strip()
            if not ref or not text:
                continue
            if any(_similar(text, x.data.get("text", "")) for x in facts):
                res.skipped_duplicates += 1
                continue
            facts.append(mem.add_record("fact", {"text": text, "about": f.get("about") or ""}, ref))
            res.facts += 1

        if secret_ids:
            res.secrets = len(mem.vault_buffer_lines(sorted(secret_ids), said_by=said_by))
        mem.mark_extracted(l.id for l in lines if l.id not in secret_ids)
        return res


def _parse_json(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise ValueError("no JSON object")
        data = json.loads(m.group(0))
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data
