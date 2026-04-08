"""
Cache Invalidator — handles the hardest CAG problem:
When a document is re-uploaded or deleted, related cached answers 
must be automatically expired. Also handles TTL-based expiration.
"""

from loguru import logger

from app.cache.semantic_cache import SemanticCache
from app.cache.cache_store import CacheStore


class CacheInvalidator:
    """
    Manages cache invalidation across document lifecycle events.
    
    Triggers:
    - Document deleted → invalidate all cached answers referencing it
    - Document re-uploaded → invalidate related cached answers
    - Manual flush → clear entire cache
    - TTL expiry → handled automatically by CacheStore
    """

    def __init__(self):
        self.semantic_cache = SemanticCache()
        self.store = CacheStore()

    def on_document_deleted(self, document_id: str) -> int:
        """
        Called when a document is deleted.
        Removes all cached responses that used this document.
        """
        count = self.semantic_cache.invalidate_document(document_id)
        logger.info(
            f"Document deletion cache invalidation: {count} entries",
            document_id=document_id,
        )
        return count

    def on_document_reuploaded(self, document_id: str) -> int:
        """
        Called when a document is re-uploaded (same name, new content).
        Cached answers based on the old content must be expired.
        """
        count = self.semantic_cache.invalidate_document(document_id)
        logger.info(
            f"Document re-upload cache invalidation: {count} entries",
            document_id=document_id,
        )
        return count

    def flush_all(self) -> int:
        """Clear the entire cache (admin operation)."""
        return self.store.flush()
