"""
Semantic Cache — cosine similarity lookup before LLM call.
Embeds the query, searches for cached responses with similar queries,
and returns a cache hit if similarity exceeds the threshold.
Sub-millisecond cache hits eliminate repeated LLM calls.
"""

import hashlib
import time
from typing import Optional

import numpy as np
from loguru import logger

from app.config.settings import get_settings
from app.cache.cache_store import CacheStore
from app.vectorstore.embedder import Embedder
from app.api.v1.schemas.response import RAGResponse


class SemanticCache:
    """
    Semantic cache using cosine similarity for query matching.
    
    Flow:
    1. Embed incoming query
    2. Compare against cached query embeddings
    3. If similarity > threshold → return cached response
    4. Otherwise → miss (proceed to full pipeline)
    """

    def __init__(self):
        self.settings = get_settings()
        self._cache_store = CacheStore()
        self.embedder = Embedder()
        self.threshold = self.settings.cache_similarity_threshold
        self._embedding_cache_key = "___embeddings_index___"

    async def lookup(
        self,
        query: str,
        document_id: Optional[str] = None,
    ) -> Optional[RAGResponse]:
        """
        Check the cache for a semantically similar query.
        
        Args:
            query: User query to look up.
            document_id: Scope to document (cache key includes this).
            
        Returns:
            RAGResponse if cache hit, None if miss.
        """
        if not self.settings.cache_enabled:
            return None

        start = time.perf_counter()

        # Generate query embedding
        query_embedding = self.embedder.embed_query(query)
        if not query_embedding:
            return None

        # Get embeddings index from cache
        index = self._get_embedding_index()
        if not index:
            return None

        # Find the most similar cached query
        best_key: Optional[str] = None
        best_score: float = 0.0

        for cache_key, entry_data in index.items():
            # Filter by document_id if specified
            if document_id and entry_data.get("document_id") != document_id:
                continue

            cached_embedding = entry_data.get("embedding")
            if not cached_embedding:
                continue

            score = self._cosine_similarity(query_embedding, cached_embedding)
            if score > best_score:
                best_score = score
                best_key = cache_key

        elapsed_ms = (time.perf_counter() - start) * 1000

        # Check if best match exceeds threshold
        if best_key and best_score >= self.threshold:
            cached = self._cache_store.get(best_key)
            if cached and "response" in cached:
                logger.info(
                    f"Cache HIT (score={best_score:.4f}, {elapsed_ms:.1f}ms)",
                    query=query[:80],
                )
                response_data = cached["response"]
                response_data["from_cache"] = True
                response_data["total_time_ms"] = round(elapsed_ms, 2)
                return RAGResponse(**response_data)

        logger.debug(
            f"Cache MISS (best_score={best_score:.4f}, {elapsed_ms:.1f}ms)",
            query=query[:80],
        )
        return None

    async def cache_response(
        self,
        query: str,
        document_id: Optional[str],
        response: RAGResponse,
    ) -> bool:
        """
        Store a query-response pair in the cache.
        
        Args:
            query: Original query.
            document_id: Document scope (if any).
            response: The RAG response to cache.
            
        Returns:
            True if stored successfully.
        """
        if not self.settings.cache_enabled:
            return False

        # Generate cache key and embedding
        cache_key = self._make_key(query, document_id)
        query_embedding = self.embedder.embed_query(query)

        # Store the response
        cache_entry = {
            "query": query,
            "document_id": document_id,
            "response": response.model_dump(),
        }
        stored = self._cache_store.set(cache_key, cache_entry)

        if stored:
            # Update embeddings index
            self._update_embedding_index(
                cache_key, query_embedding, document_id
            )
            logger.debug(f"Cached response for query: {query[:80]}")

        return stored

    def invalidate_document(self, document_id: str) -> int:
        """
        Invalidate all cached entries related to a document.
        Called when a document is re-uploaded or deleted.
        
        Returns:
            Number of entries invalidated.
        """
        index = self._get_embedding_index()
        if not index:
            return 0

        keys_to_delete = []
        for cache_key, entry_data in index.items():
            if entry_data.get("document_id") == document_id:
                keys_to_delete.append(cache_key)

        for key in keys_to_delete:
            self._cache_store.delete(key)
            if key in index:
                del index[key]

        if keys_to_delete:
            self._save_embedding_index(index)
            logger.info(
                f"Invalidated {len(keys_to_delete)} cache entries for document {document_id}"
            )

        return len(keys_to_delete)

    def _cosine_similarity(self, a: list[float], b: list[float]) -> float:
        """Compute cosine similarity between two vectors."""
        a_arr = np.array(a)
        b_arr = np.array(b)
        dot = np.dot(a_arr, b_arr)
        norm = np.linalg.norm(a_arr) * np.linalg.norm(b_arr)
        if norm == 0:
            return 0.0
        return float(dot / norm)

    def _make_key(self, query: str, document_id: Optional[str]) -> str:
        """Generate a deterministic cache key."""
        raw = f"{query.strip().lower()}|{document_id or 'all'}"
        return f"rag:{hashlib.sha256(raw.encode()).hexdigest()[:16]}"

    def _get_embedding_index(self) -> dict:
        """Load the embeddings index from cache."""
        entry = self._cache_store.get(self._embedding_cache_key)
        if entry and "index" in entry:
            return entry["index"]
        return {}

    def _update_embedding_index(
        self,
        cache_key: str,
        embedding: list[float],
        document_id: Optional[str],
    ) -> None:
        """Add an entry to the embeddings index."""
        index = self._get_embedding_index()
        index[cache_key] = {
            "embedding": embedding,
            "document_id": document_id,
            "timestamp": time.time(),
        }
        self._save_embedding_index(index)

    def _save_embedding_index(self, index: dict) -> None:
        """Persist the embeddings index."""
        self._cache_store.set(
            self._embedding_cache_key,
            {"index": index},
            ttl=86400 * 30,  # 30-day TTL on the index itself
        )
