"""Tavily web client — search + URL content extraction.

Tavily is purpose-built for LLM agents: one call returns ranked results with a
relevant snippet per result (and optionally the full cleaned page content), plus
a quick synthesized answer. That collapses the classic Search → Fetch → Extract
pipeline into a single request. Auth is a simple API key (Bearer), no OAuth.
"""
import httpx
from app.config.settings import get_settings

TAVILY_SEARCH_URL = "https://api.tavily.com/search"
TAVILY_EXTRACT_URL = "https://api.tavily.com/extract"


class WebClient:
    def __init__(self, api_key: str = "", search_depth: str = ""):
        s = get_settings()
        self._api_key = api_key or s.tavily_api_key
        self._default_depth = (search_depth or s.tavily_search_depth or "basic").lower()

    def _headers(self) -> dict:
        if not self._api_key:
            raise Exception("TAVILY_API_KEY is not configured. Add it to .env "
                            "(get a free key at https://tavily.com).")
        return {"Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json"}

    async def search(self, query: str, max_results: int = 5,
                     include_raw_content: bool = False, search_depth: str = "") -> dict:
        """Search the live web. Returns a quick answer + ranked results, each
        with title, url and a relevant snippet (and full content if requested).

        search_depth: 'basic' (1 credit, fast) or 'advanced' (2 credits, deeper).
        Falls back to the TAVILY_SEARCH_DEPTH default when not given."""
        depth = (search_depth or self._default_depth or "basic").lower()
        if depth not in ("basic", "advanced"):
            depth = "basic"
        payload = {
            "query": query,
            "max_results": max(1, min(int(max_results or 5), 10)),
            "search_depth": depth,
            "include_answer": True,
            "include_raw_content": include_raw_content,
        }
        async with httpx.AsyncClient(timeout=30.0) as c:
            resp = await c.post(TAVILY_SEARCH_URL, headers=self._headers(), json=payload)
            resp.raise_for_status()
            data = resp.json()

        results = []
        for r in data.get("results", []):
            results.append({
                "title": r.get("title", ""),
                "url": r.get("url", ""),
                "snippet": (r.get("content") or "")[:600],
                "content": (r.get("raw_content") or "")[:4000] if include_raw_content else "",
                "score": r.get("score"),
            })
        return {
            "query": query,
            "answer": data.get("answer", ""),  # Tavily's quick synthesized answer
            "results": results,
        }

    async def fetch_url(self, url: str) -> dict:
        """Fetch and extract the clean text/markdown of a single web page."""
        async with httpx.AsyncClient(timeout=45.0) as c:
            resp = await c.post(TAVILY_EXTRACT_URL, headers=self._headers(),
                                json={"urls": [url]})
            resp.raise_for_status()
            data = resp.json()

        results = data.get("results", [])
        if not results:
            failed = data.get("failed_results") or []
            raise Exception(f"Could not extract content from {url}"
                            + (f": {failed}" if failed else ""))
        item = results[0]
        return {
            "url": item.get("url", url),
            "content": (item.get("raw_content") or "")[:8000],
        }
