"""Web search via Brave. Results go back to the model, which summarises them."""

from __future__ import annotations

from .base import Tool, ToolContext, ToolRegistry, ToolResult, schema


async def web_search(ctx: ToolContext, query: str, count: int = 5) -> ToolResult:
    brave = ctx.ash.brave
    if not brave or not brave.configured:
        return ToolResult({"error": "web search isn't connected (ASH_BRAVE_API_KEY)"})
    results = await brave.search(query, count)
    return ToolResult({"query": query, "results": results,
                       "instruction": "Summarise briefly and name the sources you used."})


def register(reg: ToolRegistry) -> None:
    reg.register(Tool("web_search",
                      "Search the web for current information. Never put private details in the query.",
                      schema(["query"], query={"type": "string"}, count={"type": "integer"}), web_search))
