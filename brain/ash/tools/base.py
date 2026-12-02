"""Tool plugin system. Each tool has a name, description and JSON schema the model can call."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Awaitable, Callable

if TYPE_CHECKING:
    from ..app import Ash
    from ..sessions import Session

log = logging.getLogger(__name__)


@dataclass
class ToolContext:
    ash: "Ash"
    session: "Session"


@dataclass
class ToolResult:
    content: Any                               # what the model sees
    action: dict[str, Any] | None = None       # something the client must show or do
    ref: str | None = None                     # item this result saved/quoted ("forget that" target)
    wrote_memory: bool = False


Handler = Callable[..., Awaitable[ToolResult]]


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Handler
    touches_memory: bool = False   # results contain private data -> route the follow-up locally
    confirm: bool = False          # documented for the spec; enforced by the actions system

    def spec(self) -> dict[str, Any]:
        return {"type": "function",
                "function": {"name": self.name, "description": self.description, "parameters": self.parameters}}


def schema(required: list[str] | None = None, **props: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required or []}


@dataclass
class ToolRegistry:
    tools: dict[str, Tool] = field(default_factory=dict)

    def register(self, tool: Tool) -> None:
        self.tools[tool.name] = tool

    def specs(self) -> list[dict[str, Any]]:
        return [t.spec() for t in self.tools.values()]

    def get(self, name: str) -> Tool | None:
        return self.tools.get(name)

    async def call(self, name: str, raw_args: str | dict[str, Any], ctx: ToolContext) -> ToolResult:
        tool = self.tools.get(name)
        if not tool:
            return ToolResult({"error": f"unknown tool {name}"})
        try:
            args = raw_args if isinstance(raw_args, dict) else json.loads(raw_args or "{}")
        except json.JSONDecodeError:
            return ToolResult({"error": "arguments were not valid JSON"})
        allowed = set(tool.parameters.get("properties", {}))
        args = {k: v for k, v in args.items() if k in allowed}
        missing = [r for r in tool.parameters.get("required", []) if r not in args]
        if missing:
            return ToolResult({"error": f"missing arguments: {', '.join(missing)}"})
        try:
            return await tool.handler(ctx, **args)
        except Exception as exc:  # a broken tool shouldn't crash the turn
            log.exception("tool %s failed", name)
            return ToolResult({"error": f"{name} failed: {exc}"})
