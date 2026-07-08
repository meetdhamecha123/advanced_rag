"""
Firecrawl page-scrape client — clean, LLM-ready markdown of a full web page.

Tavily's extract works but loses structure on complex pages; Firecrawl renders the
page (incl. JS) and returns main-content markdown with tables intact, so the deep
research synthesizer reads real article bodies, not boilerplate. Raw httpx (no SDK).
"""

import httpx
from loguru import logger

from app.config.settings import get_settings

FIRECRAWL_SCRAPE_URL = "https://api.firecrawl.dev/v2/scrape"


class FirecrawlClient:
    """Scrape a URL → clean markdown. Best-effort: returns '' on failure so the
    research loop degrades gracefully (falls back to the search snippet)."""

    def __init__(self, api_key: str = "", max_chars: int = 6000):
        s = get_settings()
        self._api_key = api_key or s.firecrawl_api_key
        self._max_chars = max_chars

    @property
    def available(self) -> bool:
        return bool(self._api_key)

    async def scrape(self, url: str) -> str:
        """Return clean markdown for `url` (capped), or '' if unavailable/failed."""
        if not self._api_key or not url:
            return ""
        payload = {"url": url, "formats": ["markdown"], "onlyMainContent": True}
        try:
            async with httpx.AsyncClient(timeout=45.0) as c:
                resp = await c.post(
                    FIRECRAWL_SCRAPE_URL,
                    headers={"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"},
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            logger.warning(f"Firecrawl scrape failed for {url}: {e}")
            return ""
        md = ((data.get("data") or {}).get("markdown") or "").strip()
        return md[: self._max_chars]
