"""Reminders, commitments, recall, people, remember / forget / keep private, vault requests."""

from __future__ import annotations

import time
import uuid

from ..memory.store import Record
from ..timeutil import fmt, human_delta, parse_when
from .base import Tool, ToolContext, ToolRegistry, ToolResult, schema


def _brief(rec: Record, tz) -> dict:
    out = {"id": rec.id, "kind": rec.kind, "text": rec.text(tz)}
    if rec.due_ts:
        out["due"] = fmt(rec.due_ts, tz)
        out["due_in"] = human_delta(rec.due_ts)
    return out


async def create_reminder(ctx: ToolContext, what: str, due: str | None = None) -> ToolResult:
    ash = ctx.ash
    due_ts = parse_when(due, ash.tz)
    if due and due_ts is None:
        return ToolResult({"error": f"could not read the date {due!r}; use ISO 8601"})
    rec = ash.memory.add_record("commitment", {"owner": "me", "to": "", "what": what, "kind": "reminder"},
                                f"direct:{uuid.uuid4().hex[:8]}", due_ts=due_ts)
    return ToolResult({"saved": _brief(rec, ash.tz)}, ref=rec.ref, wrote_memory=True)


async def save_commitment(ctx: ToolContext, owner: str, what: str, to: str = "", due: str | None = None) -> ToolResult:
    ash = ctx.ash
    due_ts = parse_when(due, ash.tz)
    if due and due_ts is None:
        return ToolResult({"error": f"could not read the date {due!r}; use ISO 8601"})
    owner = "me" if owner.lower() in {"me", "i", ash.settings.owner_name.lower()} else owner
    to = "me" if to.lower() in {"me", ash.settings.owner_name.lower()} else to
    for name in (owner, to):
        if name and name != "me":
            ash.memory.upsert_person(name, "direct:commitment")
    rec = ash.memory.add_record("commitment", {"owner": owner, "to": to, "what": what},
                                f"direct:{uuid.uuid4().hex[:8]}", due_ts=due_ts)
    return ToolResult({"saved": _brief(rec, ash.tz)}, ref=rec.ref, wrote_memory=True)


async def list_commitments(ctx: ToolContext, scope: str = "open", person: str = "") -> ToolResult:
    ash = ctx.ash
    status = None if scope == "all" else "open"
    recs = ash.memory.list_records("commitment", status=status)
    if scope == "due_soon":
        horizon = time.time() + 3 * 86400
        recs = [r for r in recs if r.due_ts and r.due_ts <= horizon]
    if person:
        p = person.lower()
        recs = [r for r in recs if p in (r.data.get("owner", "") + " " + r.data.get("to", "")).lower()]
    return ToolResult({"commitments": [_brief(r, ash.tz) for r in recs[:25]], "count": len(recs)})


async def update_commitment(ctx: ToolContext, id: str, status: str | None = None, due: str | None = None) -> ToolResult:
    ash = ctx.ash
    rec = ash.memory.get_record(id)
    if not rec or rec.kind != "commitment":
        return ToolResult({"error": "no such commitment"})
    cols = {}
    if status:
        if status not in {"open", "done", "cancelled"}:
            return ToolResult({"error": "status must be open, done or cancelled"})
        cols["status"] = status
    if due:
        ts = parse_when(due, ash.tz)
        if ts is None:
            return ToolResult({"error": "bad date"})
        cols["due_ts"] = ts
        cols["notify_state"] = ""   # re-arm notifications for the new date
    rec = ash.memory.update_record(id, **cols)
    return ToolResult({"updated": _brief(rec, ash.tz)}, ref=rec.ref, wrote_memory=True)


async def recall(ctx: ToolContext, query: str, kind: str = "") -> ToolResult:
    ash = ctx.ash
    kinds = [kind] if kind in {"person", "commitment", "event", "fact"} else None
    recs = ash.memory.search(query, kinds=kinds, k=8)
    lines = ash.memory.buffer_search(query, days=ash.settings.buffer_days, k=5)
    ref = recs[0].ref if recs else (lines[0].ref if lines else None)
    return ToolResult({
        "memories": [_brief(r, ash.tz) for r in recs],
        "recent_transcript": [{"when": fmt(l.ts, ash.tz), "speaker": l.speaker, "text": l.text} for l in lines],
    }, ref=ref)


async def search_conversation(ctx: ToolContext, query: str, days: float = 7) -> ToolResult:
    ash = ctx.ash
    days = min(float(days), ash.settings.buffer_days)
    hits = ash.memory.buffer_search(query, days=days, k=4)
    out = []
    for h in hits:
        around = ash.memory.buffer_context(h.id, 2, 2)
        out.append({"when": fmt(h.ts, ash.tz),
                    "lines": [{"speaker": l.speaker, "text": l.text} for l in around]})
    return ToolResult({"matches": out, "note": "raw transcript, last 7 days only"},
                      ref=hits[0].ref if hits else None)


async def remember(ctx: ToolContext, text: str, about: str = "") -> ToolResult:
    ash = ctx.ash
    src = f"direct:{uuid.uuid4().hex[:8]}"
    if about:
        person = ash.memory.upsert_person(about, src, details=[text])
        rec = ash.memory.add_record("fact", {"text": text, "about": person.data["name"]}, src)
    else:
        rec = ash.memory.add_record("fact", {"text": text}, src)
    return ToolResult({"saved": _brief(rec, ash.tz)}, ref=rec.ref, wrote_memory=True)


async def person_info(ctx: ToolContext, name: str) -> ToolResult:
    ash = ctx.ash
    people = ash.memory.find_people(name)
    if not people:
        hits = ash.memory.search(name, kinds=["person"], k=3)
        if not hits:
            return ToolResult({"found": False})
        people = hits
    out = []
    for p in people[:3]:
        n = p.data.get("name", "")
        related = [r for r in ash.memory.search(n, kinds=["commitment", "event", "fact"], k=8)]
        out.append({
            "person": p.data | {"id": p.id},
            "last_mentioned": human_delta(p.last_mentioned) if p.last_mentioned else None,
            "related": [_brief(r, ash.tz) for r in related],
        })
        ash.memory.touch_person(p.id)
    return ToolResult({"found": True, "people": out}, ref=people[0].ref)


async def save_person(ctx: ToolContext, name: str, relation: str = "", phone: str = "", email: str = "",
                      details: str = "") -> ToolResult:
    ash = ctx.ash
    rec = ash.memory.upsert_person(name, f"direct:{uuid.uuid4().hex[:8]}", relation=relation or None,
                                   phone=phone or None, email=email or None,
                                   details=[details] if details else [])
    return ToolResult({"saved": rec.data | {"id": rec.id}}, ref=rec.ref, wrote_memory=True)


async def forget(ctx: ToolContext, target: str = "last") -> ToolResult:
    ash = ctx.ash
    ref = ctx.session.last_item if target in ("last", "", "that") else target
    if ref and not ref.split(":")[0] in {"buffer", "record", "vault"}:
        ref = f"record:{ref}"
    if not ref:
        prev = ctx.session.previous_owner_line
        ref = f"buffer:{prev}" if prev else None
    if not ref:
        return ToolResult({"error": "nothing recent to forget; ask what to forget"})
    what = ash.memory.describe(ref)
    removed = ash.memory.forget(ref)
    ctx.session.last_item = None
    if sum(removed.values()) == 0:
        return ToolResult({"forgotten": False, "note": "it was already gone"})
    return ToolResult({"forgotten": True, "what": what, "removed": removed}, wrote_memory=True)


async def keep_private(ctx: ToolContext, said_by: str = "", text: str = "") -> ToolResult:
    """Move something into the vault. With no text: the item just saved, or what was said before this."""
    ash = ctx.ash
    sess = ctx.session
    if text:
        entry = ash.memory.vault_add(text, said_by or "me", f"direct:{uuid.uuid4().hex[:8]}")
        return ToolResult({"vaulted": True}, ref=entry.ref, wrote_memory=True)
    ref = sess.last_item
    line_ids: list[int] = []
    if ref and ref.startswith("record:"):
        rec = ash.memory.get_record(ref.split(":", 1)[1])
        if rec:
            if rec.source_ref.startswith("buffer:"):
                line_ids.append(int(rec.source_ref.split(":")[1]))
            else:
                entry = ash.memory.vault_add(rec.text(ash.tz), said_by or "me", rec.source_ref)
                ash.memory.delete_record(rec.id)
                sess.last_item = entry.ref
                return ToolResult({"vaulted": True}, ref=entry.ref, wrote_memory=True)
    elif ref and ref.startswith("buffer:"):
        line_ids.append(int(ref.split(":")[1]))
    elif sess.previous_owner_line:
        line_ids.append(sess.previous_owner_line)
    if not line_ids:
        return ToolResult({"error": "nothing recent to make private; ask what to keep private"})
    moved = ash.memory.vault_buffer_lines(line_ids, said_by=said_by or "me")
    sess.last_item = moved[0].ref if moved else None
    return ToolResult({"vaulted": bool(moved), "lines": len(moved)}, ref=sess.last_item, wrote_memory=True)


async def open_vault(ctx: ToolContext, query: str = "") -> ToolResult:
    action = ctx.ash.actions.create("vault_unlock", {"query": query}, ctx.session.id, status="pending")
    return ToolResult({"status": "locked", "instruction": "Tell Meji to unlock with fingerprint or PIN. "
                       "Never guess or reveal vault content yourself."}, action=action)


def register(reg: ToolRegistry) -> None:
    iso = {"type": "string", "description": "ISO 8601 local date-time, e.g. 2026-12-05T17:00"}
    reg.register(Tool("create_reminder", "Set a reminder for Meji. Use for 'remind me to...'.",
                      schema(["what"], what={"type": "string"}, due=iso), create_reminder, touches_memory=True))
    reg.register(Tool("save_commitment",
                      "Save a promise: who promised what to whom, and when it's due. owner/to are 'me' or a name.",
                      schema(["owner", "what"], owner={"type": "string"}, to={"type": "string"},
                             what={"type": "string"}, due=iso), save_commitment, touches_memory=True))
    reg.register(Tool("list_commitments", "List promises and reminders.",
                      schema(scope={"type": "string", "enum": ["open", "due_soon", "all"]},
                             person={"type": "string"}), list_commitments, touches_memory=True))
    reg.register(Tool("update_commitment", "Mark a commitment done/cancelled, or change its due date.",
                      schema(["id"], id={"type": "string"},
                             status={"type": "string", "enum": ["open", "done", "cancelled"]}, due=iso),
                      update_commitment, touches_memory=True))
    reg.register(Tool("recall", "Search long-term memory and the recent transcript.",
                      schema(["query"], query={"type": "string"},
                             kind={"type": "string", "enum": ["person", "commitment", "event", "fact", ""]}),
                      recall, touches_memory=True))
    reg.register(Tool("search_conversation",
                      "Search the raw transcript of the last 7 days, e.g. 'what did she say about the deadline'.",
                      schema(["query"], query={"type": "string"}, days={"type": "number"}),
                      search_conversation, touches_memory=True))
    reg.register(Tool("remember", "Save a fact Meji asked to remember ('Ash, remember that...').",
                      schema(["text"], text={"type": "string"},
                             about={"type": "string", "description": "person it is about, if any"}),
                      remember, touches_memory=True))
    reg.register(Tool("person_info", "Everything known about a person.",
                      schema(["name"], name={"type": "string"}), person_info, touches_memory=True))
    reg.register(Tool("save_person", "Save or update a person (contact details, how Meji knows them).",
                      schema(["name"], name={"type": "string"}, relation={"type": "string"},
                             phone={"type": "string"}, email={"type": "string"}, details={"type": "string"}),
                      save_person, touches_memory=True))
    reg.register(Tool("forget",
                      "Delete something for good ('Ash, forget that'). target='last' means the last item "
                      "saved or quoted; or pass an item id.",
                      schema(target={"type": "string"}), forget, touches_memory=True))
    reg.register(Tool("keep_private",
                      "Move something into the locked vault ('keep that private'). With no text, vaults the "
                      "item just saved or what was said just before.",
                      schema(said_by={"type": "string"}, text={"type": "string"}), keep_private,
                      touches_memory=True))
    reg.register(Tool("open_vault", "Meji asks for something private. Requests a fingerprint/PIN unlock.",
                      schema(query={"type": "string"}), open_vault, touches_memory=True))
