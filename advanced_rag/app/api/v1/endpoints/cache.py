"""
Cache admin endpoints — inspect, flush, and view stats for the CAG semantic cache.
"""

from fastapi import APIRouter
from loguru import logger

from app.services.cache_service import CacheService

router = APIRouter(prefix="/cache", tags=["Cache"])


@router.get("/stats", summary="Cache statistics")
async def cache_stats():
    """Return current cache statistics (entries, size, status)."""
    service = CacheService()
    return service.get_stats()


@router.delete("/flush", summary="Flush entire cache")
async def flush_cache():
    """Clear all cached query-response pairs."""
    service = CacheService()
    result = service.flush()
    logger.info("Cache flushed via admin endpoint")
    return result


@router.delete(
    "/invalidate/{document_id}",
    summary="Invalidate cache for a document",
)
async def invalidate_document_cache(document_id: str):
    """Remove all cached entries related to a specific document."""
    service = CacheService()
    result = service.invalidate_document(document_id)
    return result
