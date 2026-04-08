"""
Cache Service — admin operations for the CAG semantic cache.
Inspect, flush, and view stats.
"""

from loguru import logger

from app.cache.cache_store import CacheStore
from app.cache.cache_invalidator import CacheInvalidator


class CacheService:
    """Admin operations for the semantic cache."""

    def __init__(self):
        self.store = CacheStore()
        self.invalidator = CacheInvalidator()

    def get_stats(self) -> dict:
        """Return cache statistics."""
        return self.store.stats()

    def flush(self) -> dict:
        """Flush the entire cache."""
        count = self.invalidator.flush_all()
        return {
            "flushed": True,
            "entries_removed": count,
        }

    def invalidate_document(self, document_id: str) -> dict:
        """Invalidate cache entries for a specific document."""
        count = self.invalidator.on_document_deleted(document_id)
        return {
            "document_id": document_id,
            "entries_invalidated": count,
        }
