"""SMS, email and WhatsApp. Nothing is ever sent without Meji confirming on the phone."""

from __future__ import annotations

import re

from .base import Tool, ToolContext, ToolRegistry, ToolResult, schema

_PHONE = re.compile(r"^\+?[\d\s\-()]{7,}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _resolve(ctx: ToolContext, to: str, field: str) -> tuple[dict | None, ToolResult | None]:
    """Turn a name or raw number/email into a recipient, or explain why not."""
    to = to.strip()
    if field == "phone" and _PHONE.match(to):
        return {"to_name": to, "number": re.sub(r"[\s\-()]", "", to), "known": False}, None
    if field == "email" and _EMAIL.match(to):
        return {"to_name": to, "email": to, "known": False}, None
    people = ctx.ash.memory.find_people(to)
    if not people:
        return None, ToolResult({"error": f"I don't know who {to!r} is. Ask Meji for their "
                                          f"{'number' if field == 'phone' else 'email'}, or to sync contacts."})
    with_field = [p for p in people if p.data.get(field)]
    if len(with_field) > 1:
        names = [f"{p.data['name']} ({p.data.get('relation') or 'no note'})" for p in with_field]
        return None, ToolResult({"error": "more than one match; ask which one", "candidates": names})
    if not with_field:
        return None, ToolResult({"error": f"no {field} saved for {people[0].data['name']}; ask Meji for it"})
    p = with_field[0]
    key = "number" if field == "phone" else "email"
    return {"to_name": p.data["name"], key: p.data[field], "known": True, "person_id": p.id}, None


def _pending(ctx: ToolContext, kind: str, payload: dict) -> ToolResult:
    action = ctx.ash.actions.create(kind, payload, ctx.session.id)
    return ToolResult(
        {"status": "waiting for Meji to confirm on the phone", "action_id": action["id"],
         "recipient": payload.get("to_name"),
         "instruction": "Tell Meji it's ready to check. Do not say it was sent."},
        action=action)


async def send_sms(ctx: ToolContext, to: str, body: str) -> ToolResult:
    rcpt, err = _resolve(ctx, to, "phone")
    if err:
        return err
    return _pending(ctx, "send_sms", rcpt | {"body": body})


async def send_email(ctx: ToolContext, to: str, subject: str, body: str) -> ToolResult:
    if not (ctx.ash.gmail and ctx.ash.gmail.configured):
        return ToolResult({"error": "Gmail isn't connected yet"})
    rcpt, err = _resolve(ctx, to, "email")
    if err:
        return err
    return _pending(ctx, "send_email", rcpt | {"subject": subject, "body": body})


async def whatsapp_message(ctx: ToolContext, to: str, body: str) -> ToolResult:
    rcpt, err = _resolve(ctx, to, "phone")
    if err:
        return err
    result = _pending(ctx, "whatsapp", rcpt | {"body": body})
    result.content["instruction"] = ("Tell Meji to check the draft; WhatsApp will open pre-filled "
                                     "and he taps send himself.")
    return result


def register(reg: ToolRegistry) -> None:
    reg.register(Tool("send_sms", "Draft an SMS. Meji confirms on the phone before it sends.",
                      schema(["to", "body"], to={"type": "string", "description": "name or number"},
                             body={"type": "string"}), send_sms, touches_memory=True, confirm=True))
    reg.register(Tool("send_email", "Draft an email via Gmail. Meji confirms before it sends.",
                      schema(["to", "subject", "body"], to={"type": "string", "description": "name or address"},
                             subject={"type": "string"}, body={"type": "string"}),
                      send_email, touches_memory=True, confirm=True))
    reg.register(Tool("whatsapp_message", "Draft a WhatsApp message; opens WhatsApp pre-filled for Meji to send.",
                      schema(["to", "body"], to={"type": "string", "description": "name or number"},
                             body={"type": "string"}), whatsapp_message, touches_memory=True, confirm=True))
