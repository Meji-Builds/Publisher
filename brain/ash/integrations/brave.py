"""Brave Search API client."""

from __future__ import annotations

import httpx

SEARCH_URL = "https://api.search.brave.com/res/v1/web/search"


class BraveSearch:
    def __init__(self, api_key: str, http: httpx.AsyncClient | None = None):
        self.api_key = api_key
        self._http = http or httpx.AsyncClient(timeout=15)

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    async def search(self, query: str, count: int = 5) -> list[dict[str, str]]:
        resp = await self._http.get(
            SEARCH_URL, params={"q": query, "count": max(1, min(count, 10))},
            headers={"Accept": "application/json", "X-Subscription-Token": self.api_key})
        if resp.status_code == 429:
            raise RuntimeError("Brave rate limit reached; try again shortly")
        resp.raise_for_status()
        results = (resp.json().get("web") or {}).get("results") or []
        return [{"title": r.get("title", ""), "url": r.get("url", ""),
                 "snippet": r.get("description", ""), "age": r.get("age", "")} for r in results]
