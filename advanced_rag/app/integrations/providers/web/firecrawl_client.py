"""
Firecrawl page-scrape client — clean, LLM-ready markdown of a full web page.

Tavily's extract works but loses structure on complex pages; Firecrawl renders the
page (incl. JS) and returns main-content markdown with tables intact, so the deep
research synthesizer reads real article bodies, not boilerplate. Raw httpx (no SDK).
"""

import asyncio
from typing import Any, AsyncIterator, Optional

import httpx
from loguru import logger

from app.config.settings import get_settings

FIRECRAWL_SCRAPE_URL = "https://api.firecrawl.dev/v2/scrape"
FIRECRAWL_CRAWL_URL = "https://api.firecrawl.dev/v2/crawl"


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

    # ── Structured extraction (Path A: Firecrawl does it server-side) ──────────
    async def scrape_json(self, url: str, schema: dict, prompt: str = "") -> Optional[dict]:
        """Scrape ONE url and have Firecrawl extract `schema` server-side.

        This is the zero-LLM-token path — no Claude call per page. Returns the parsed
        object, or None when unavailable/failed so the caller can fall back to Path B.
        """
        if not self._api_key or not url:
            return None
        fmt: dict[str, Any] = {"type": "json", "schema": schema}
        if prompt:
            fmt["prompt"] = prompt
        payload = {"url": url, "formats": [fmt], "onlyMainContent": True}
        try:
            async with httpx.AsyncClient(timeout=90.0) as c:
                resp = await c.post(
                    FIRECRAWL_SCRAPE_URL,
                    headers={"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"},
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            logger.warning(f"Firecrawl scrape_json failed for {url}: {e}")
            return None
        return ((data.get("data") or {}).get("json")) or None

    async def crawl_start(self, url: str, limit: int, schema: Optional[dict] = None,
                          prompt: str = "") -> Optional[str]:
        """Kick off an async crawl. Returns the job id, or None on failure.

        `limit` is the hard page cap — Firecrawl stops there, which is what bounds
        both credit spend and job duration.
        """
        if not self._api_key or not url:
            return None
        scrape_opts: dict[str, Any] = {"onlyMainContent": True}
        if schema:
            fmt: dict[str, Any] = {"type": "json", "schema": schema}
            if prompt:
                fmt["prompt"] = prompt
            scrape_opts["formats"] = [fmt, "markdown"]
        else:
            scrape_opts["formats"] = ["markdown"]
        payload = {"url": url, "limit": int(limit), "scrapeOptions": scrape_opts}
        try:
            async with httpx.AsyncClient(timeout=60.0) as c:
                resp = await c.post(
                    FIRECRAWL_CRAWL_URL,
                    headers={"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"},
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            logger.warning(f"Firecrawl crawl_start failed for {url}: {e}")
            return None
        return data.get("id") or None

    async def crawl_watch(self, job_id: str, poll_seconds: float = 2.0,
                          max_wait_seconds: float = 600.0) -> AsyncIterator[dict]:
        """Poll a crawl job and yield each status snapshot as it changes.

        Firecrawl's crawl is an async job with no per-page push, so 'live' progress
        means polling and surfacing the completed count. Yields dicts shaped
        {status, completed, total, data} — the caller turns those into timeline steps.
        Stops on a terminal status or when max_wait_seconds elapses.
        """
        if not self._api_key or not job_id:
            return
        url = f"{FIRECRAWL_CRAWL_URL}/{job_id}"
        headers = {"Authorization": f"Bearer {self._api_key}"}
        waited = 0.0
        last_completed = -1
        async with httpx.AsyncClient(timeout=60.0) as c:
            while waited < max_wait_seconds:
                try:
                    resp = await c.get(url, headers=headers)
                    resp.raise_for_status()
                    snap = resp.json()
                except Exception as e:
                    logger.warning(f"Firecrawl crawl_watch poll failed ({job_id}): {e}")
                    return
                status = (snap.get("status") or "").lower()
                completed = int(snap.get("completed") or 0)
                # Only surface a step when something actually moved (avoids UI spam).
                if completed != last_completed or status in ("completed", "failed", "cancelled"):
                    last_completed = completed
                    yield {"status": status, "completed": completed,
                           "total": int(snap.get("total") or 0), "data": snap.get("data") or []}
                if status in ("completed", "failed", "cancelled"):
                    return
                await asyncio.sleep(poll_seconds)
                waited += poll_seconds
        logger.warning(f"Firecrawl crawl_watch timed out after {max_wait_seconds}s ({job_id})")
