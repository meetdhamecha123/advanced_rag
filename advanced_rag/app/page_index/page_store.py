"""
Page Indexer — splits documents into full pages and stores them.
Completely Qdrant-independent — uses BM25 scoring on stored pages.
Handles queries that need long context that chunking would destroy.

Uses aiofiles for async file I/O so reads/writes don't block the event loop.
Synchronous methods are kept for backward compatibility in non-async contexts.
"""

import json
import hashlib
from pathlib import Path
from typing import Optional

import aiofiles

from loguru import logger

from app.config.settings import get_settings
from app.loaders.base_loader import LoadedPage


class PageStore:
    """
    Disk-backed key-value page storage.
    Stores full pages as JSON files sharded by document ID.

    Provides both sync and async methods:
      - store_pages / store_pages_async
      - get_pages / get_pages_async
    """

    def __init__(self, store_dir: Optional[str] = None):
        settings = get_settings()
        self.store_dir = Path(store_dir or settings.page_index_dir)
        self.store_dir.mkdir(parents=True, exist_ok=True)

    def _doc_path(self, document_id: str) -> Path:
        """Get the storage path for a document's pages."""
        return self.store_dir / f"{document_id}.json"

    # ── Sync methods (backward compat, used in ingestion pipeline) ────────

    def store_pages(self, document_id: str, pages: list[LoadedPage]) -> int:
        """
        Store pages for a document (synchronous).
        Returns the number of pages stored.
        """
        data = self._serialize_pages(pages)
        path = self._doc_path(document_id)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

        logger.info(f"Stored {len(data)} pages for document {document_id}")
        return len(data)

    def get_pages(self, document_id: str) -> list[dict]:
        """Retrieve all stored pages for a document (synchronous)."""
        path = self._doc_path(document_id)
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding="utf-8"))

    # ── Async methods (for retrieval pipeline, doesn't block event loop) ──

    async def store_pages_async(self, document_id: str, pages: list[LoadedPage]) -> int:
        """
        Store pages for a document (async — non-blocking).
        Returns the number of pages stored.
        """
        data = self._serialize_pages(pages)
        path = self._doc_path(document_id)
        content = json.dumps(data, ensure_ascii=False)

        async with aiofiles.open(path, mode="w", encoding="utf-8") as f:
            await f.write(content)

        logger.info(f"Stored {len(data)} pages for document {document_id} (async)")
        return len(data)

    async def get_pages_async(self, document_id: str) -> list[dict]:
        """Retrieve all stored pages for a document (async — non-blocking)."""
        path = self._doc_path(document_id)
        if not path.exists():
            return []

        async with aiofiles.open(path, mode="r", encoding="utf-8") as f:
            content = await f.read()

        return json.loads(content)

    # ── Common methods ────────────────────────────────────────────────────

    def get_page(self, document_id: str, page_number: int) -> Optional[dict]:
        """Retrieve a specific page by number."""
        pages = self.get_pages(document_id)
        for page in pages:
            if page["page_number"] == page_number:
                return page
        return None

    def delete_document(self, document_id: str) -> bool:
        """Delete all stored pages for a document."""
        path = self._doc_path(document_id)
        if path.exists():
            path.unlink()
            logger.info(f"Deleted page index for document {document_id}")
            return True
        return False

    def list_documents(self) -> list[str]:
        """List all document IDs in the page store."""
        return [p.stem for p in self.store_dir.glob("*.json")]

    def _serialize_pages(self, pages: list[LoadedPage]) -> list[dict]:
        """Convert LoadedPage objects to serializable dicts, skipping empty pages."""
        data = []
        for page in pages:
            if page.is_empty():
                continue
            data.append({
                "page_number": page.page_number,
                "content": page.content,
                "word_count": page.word_count,
                "metadata": page.metadata,
            })
        return data


class PageIndexer:
    """
    Indexes document pages for vectorless BM25 retrieval.
    Works with PageStore for persistence and provides search interface.
    """

    def __init__(self):
        self.store = PageStore()

    def index_document(self, document_id: str, pages: list[LoadedPage]) -> int:
        """
        Index all pages from a loaded document.
        Returns number of pages indexed.
        """
        return self.store.store_pages(document_id, pages)

    def delete_document(self, document_id: str) -> bool:
        """Remove a document from the page index."""
        return self.store.delete_document(document_id)

    def get_all_pages(self, document_id: str) -> list[dict]:
        """Get all pages for a document (used by page_index_retriever)."""
        return self.store.get_pages(document_id)
