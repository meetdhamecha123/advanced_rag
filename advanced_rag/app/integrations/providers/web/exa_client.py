"""
Exa neural search client — embedding-based "find pages like this idea" search.

Complements Tavily: Tavily is keyword + freshness; Exa is semantic/neural, which
surfaces conceptually-relevant sources a keyword search misses. Used by the deep
research planner alongside Tavily for breadth. Raw httpx (no SDK) to match the
Tavily client and avoid a new dependency.
"""

from typing import Optional

import httpx
from loguru import logger

from app.config.settings import get_settings

EXA_SEARCH_URL = "https://api.exa.ai/search"


class ExaClient:
    """Neural web search via Exa. Returns unified result dicts:
    {title, url, snippet, content, score, date, source}."""

    def __init__(self, api_key: str = ""):
        s = get_settings()
        self._api_key = api_key or s.exa_api_key

    @property
    def available(self) -> bool:
        return bool(self._api_key)

    async def search(self, query: str, num_results: int = 5) -> list[dict]:
        """Search the web semantically. Returns [] on any failure (best-effort —
        the planner also has Tavily, so one provider failing must not break research)."""
        if not self._api_key:
            return []
        payload = {
            "query": query,
            "numResults": num_results,
            # Ask Exa to return page text so we get a usable snippet without a fetch.
            "contents": {"text": {"maxCharacters": 1200}},
        }
        try:
            async with httpx.AsyncClient(timeout=30.0) as c:
                resp = await c.post(
                    EXA_SEARCH_URL,
                    headers={"x-api-key": self._api_key, "Content-Type": "application/json"},
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            logger.warning(f"Exa search failed for {query!r}: {e}")
            return []

        out: list[dict] = []
        for r in data.get("results", []):
            url = (r.get("url") or "").strip()
            if not url:
                continue
            out.append({
                "title": r.get("title") or url,
                "url": url,
                "snippet": (r.get("text") or "")[:600],
                "content": "",                       # full content filled later by Firecrawl
                "score": r.get("score"),             # Exa may return None
                "date": r.get("publishedDate"),
                "source": "exa",
            })
        return out
