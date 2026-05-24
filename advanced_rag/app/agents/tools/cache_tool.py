"""
Cache Tool — provides semantic cache lookup and storage for agents.

Agents can check if a similar query was answered before (cache hit)
and store new answers for future reuse.
"""

from typing import Optional

from loguru import logger

from app.cache.semantic_cache import SemanticCache
from app.api.v1.schemas.response import RAGResponse


class CacheTool:
    """
    Tool for semantic cache operations.

    Wraps the existing SemanticCache for agent use.
    """

    def __init__(self):
        self._cache = SemanticCache()

    async def lookup(
        self,
        query: str,
        document_ids: Optional[list[str]] = None,
    ) -> Optional[RAGResponse]:
        """
        Check if a similar query exists in the cache.

        Args:
            query: The query to look up.
            document_ids: Document scope for cache key.

        Returns:
            Cached RAGResponse if found, None otherwise.
        """
        cache_key = (
            ",".join(sorted(document_ids)) if document_ids else None
        )

        try:
            cached = await self._cache.lookup(query, cache_key)
            if cached:
                logger.debug(f"CacheTool: hit for: {query[:60]}")
            return cached
        except Exception as e:
            logger.warning(f"CacheTool lookup failed: {e}")
            return None

    async def store(
        self,
        query: str,
        response: RAGResponse,
        document_ids: Optional[list[str]] = None,
    ) -> None:
        """
        Store a query-response pair in the cache.

        Args:
            query: The original query.
            response: The RAG response to cache.
            document_ids: Document scope for cache key.
        """
        cache_key = (
            ",".join(sorted(document_ids)) if document_ids else None
        )

        try:
            await self._cache.cache_response(query, cache_key, response)
            logger.debug(f"CacheTool: stored for: {query[:60]}")
        except Exception as e:
            logger.warning(f"CacheTool store failed: {e}")
