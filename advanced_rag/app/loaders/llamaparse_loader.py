"""
LlamaParse PDF loader — layout/table-aware PDF parsing for the 100-PDF corpus.

PyMuPDF (the default `PDFLoader`) extracts a flat text stream: it loses table
structure, multi-column order, and headers/footers bleed into the body. For dense
reports, invoices, and academic PDFs that wrecks chunk quality and therefore retrieval.
LlamaParse renders each page to clean, structure-preserving **markdown** (tables become
markdown tables), which chunks far better.

Contract (BaseLoader): never crash the pipeline. If LlamaParse is unconfigured, errors,
or times out, we transparently fall back to the existing PyMuPDF `PDFLoader`, so a single
bad file or an API hiccup never loses a document — it just parses with the local engine.

Uses the LlamaIndex Cloud REST API directly (raw httpx, no SDK), matching the Exa /
Firecrawl clients.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
from loguru import logger

from app.loaders.base_loader import BaseLoader, LoadedPage, LoaderResult
from app.loaders.pdf_loader import PDFLoader
from app.config.settings import get_settings
from app.utils.text_utils import clean_text

_BASE = "https://api.cloud.llamaindex.ai/api/parsing"


class LlamaParseLoader(BaseLoader):
    """Parse PDFs via LlamaParse → per-page markdown; fall back to PyMuPDF on any failure."""

    supported_mime_types = ["application/pdf"]

    def __init__(self):
        s = get_settings()
        self._api_key = s.llama_parse_api_key
        self._result_type = (s.llama_parse_result_type or "markdown").lower()
        self._timeout_s = max(30, int(s.llama_parse_timeout_s or 180))
        self._fallback = PDFLoader()

    @property
    def available(self) -> bool:
        return bool(self._api_key)

    async def load(self, file_path: Path) -> LoaderResult:
        """Parse with LlamaParse; on ANY problem, degrade to the PyMuPDF loader."""
        if not self._api_key:
            return await self._fallback.load(file_path)
        try:
            pages_data = await self._parse(file_path)
            if not pages_data:
                logger.warning(f"LlamaParse returned no pages for {file_path.name}; using PyMuPDF")
                return await self._fallback.load(file_path)
            return self._to_result(file_path, pages_data)
        except Exception as e:
            logger.warning(f"LlamaParse failed for {file_path.name} ({e}); falling back to PyMuPDF")
            return await self._fallback.load(file_path)

    # ── LlamaParse REST flow: upload → poll → fetch per-page JSON ─────────────
    async def _parse(self, file_path: Path) -> list[dict]:
        headers = {"Authorization": f"Bearer {self._api_key}", "accept": "application/json"}
        file_bytes = file_path.read_bytes()

        async with httpx.AsyncClient(timeout=60.0) as c:
            # 1) Upload the document → job id
            up = await c.post(
                f"{_BASE}/upload",
                headers=headers,
                files={"file": (file_path.name, file_bytes, "application/pdf")},
                data={"result_type": self._result_type},
            )
            up.raise_for_status()
            job_id = (up.json() or {}).get("id")
            if not job_id:
                raise RuntimeError("no job id in upload response")

            # 2) Poll until the job leaves the PENDING state (bounded by timeout)
            deadline = asyncio.get_event_loop().time() + self._timeout_s
            delay = 2.0
            while True:
                st = await c.get(f"{_BASE}/job/{job_id}", headers=headers)
                st.raise_for_status()
                status = (st.json() or {}).get("status", "").upper()
                if status in ("SUCCESS", "PARTIAL_SUCCESS", "COMPLETED"):
                    break
                if status in ("ERROR", "FAILED", "CANCELLED"):
                    raise RuntimeError(f"job status {status}")
                if asyncio.get_event_loop().time() > deadline:
                    raise TimeoutError(f"job {job_id} not done in {self._timeout_s}s")
                await asyncio.sleep(delay)
                delay = min(delay * 1.4, 10.0)  # gentle backoff

            # 3) Fetch the structured per-page result
            res = await c.get(f"{_BASE}/job/{job_id}/result/json", headers=headers)
            res.raise_for_status()
            return (res.json() or {}).get("pages", []) or []

    def _to_result(self, file_path: Path, pages_data: list[dict]) -> LoaderResult:
        want_md = self._result_type == "markdown"
        pages: list[LoadedPage] = []
        for i, pg in enumerate(pages_data):
            # Prefer markdown ('md'); fall back to plain 'text' if that's what's present.
            raw = (pg.get("md") if want_md else pg.get("text")) or pg.get("text") or pg.get("md") or ""
            cleaned = clean_text(raw)
            if not cleaned.strip():
                continue
            page_no = int(pg.get("page", i + 1) or (i + 1))
            pages.append(LoadedPage(
                content=cleaned,
                page_number=page_no,
                metadata={
                    "source": file_path.name,
                    "page": page_no,
                    "total_pages": len(pages_data),
                    "parser": "llamaparse",
                    "format": self._result_type,
                },
            ))

        total_words = sum(p.word_count for p in pages)
        logger.info(
            f"📄 LlamaParse: {file_path.name} → {len(pages)}/{len(pages_data)} pages, "
            f"{total_words} words ({self._result_type})"
        )
        if not pages:
            # Nothing usable — let the caller's fallback contract handle it.
            raise RuntimeError("no non-empty pages after cleaning")
        return LoaderResult(
            pages=pages,
            total_pages=len(pages_data),
            document_metadata={"parser": "llamaparse", "format": self._result_type},
        )
