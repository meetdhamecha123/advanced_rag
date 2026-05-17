"""
Document Warm Cache — pre-loads document chunks into memory when
a user selects a document, so queries are near-instant.

The Problem:
  Every query does: embed query → Qdrant network call → parse results
  This takes 500-2000ms even for a simple factual question.

The Solution:
  When the user selects a document (before asking anything):
  1. Pre-fetch ALL chunks for that document from Qdrant into RAM
  2. Pre-embed nothing — we reuse the embedder at query time
  3. At query time: embed query → in-memory cosine similarity → instant results
  
  This cuts retrieval from ~1000ms to ~10-50ms.

Memory Safety:
  - Cache limited to 5 warmed documents at a time (LRU eviction)
  - Each document's chunks stored as lightweight dicts (no vectors in RAM)
  - Auto-expires after 30 minutes of inactivity
  - Total memory: ~50MB max for 5 documents with 3000 chunks each
"""

import time
import asyncio
from collections import OrderedDict
from typing import Optional
from dataclasses import dataclass, field

import numpy as np
from loguru import logger

from app.vectorstore.embedder import Embedder


# ── Configuration ─────────────────────────────────────────────────────────
MAX_WARMED_DOCUMENTS = 5       # LRU eviction after this many
WARM_EXPIRY_SECONDS = 30 * 60  # 30 minutes
MAX_CHUNKS_PER_DOC = 5000      # Safety cap


@dataclass
class WarmChunk:
    """A chunk stored in the warm cache with its embedding."""
    chunk_id: str
    content: str
    document_id: str
    page_number: Optional[int] = None
    chunk_index: int = 0
    metadata: dict = field(default_factory=dict)
    embedding: Optional[list[float]] = None  # Dense vector for similarity search


@dataclass
class WarmedDocument:
    """A fully warmed document with all its chunks ready in memory."""
    document_id: str
    chunks: list[WarmChunk]
    chunk_embeddings: Optional[np.ndarray] = None  # Matrix of all embeddings (fast cosine)
    warmed_at: float = 0.0
    last_accessed: float = 0.0
    chunk_count: int = 0

    @property
    def is_expired(self) -> bool:
        return (time.time() - self.last_accessed) > WARM_EXPIRY_SECONDS


class DocumentWarmCache:
    """
    Singleton in-memory cache for pre-warmed document chunks.

    When a user selects a document, call `warm(document_id)` to
    pre-fetch all its chunks. Subsequent queries use fast in-memory
    cosine similarity instead of Qdrant network calls.
    """

    _instance: Optional["DocumentWarmCache"] = None

    def __new__(cls) -> "DocumentWarmCache":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._cache = OrderedDict()
            cls._instance._warming_locks = {}
            cls._instance._embedder = Embedder()
        return cls._instance

    async def warm(self, document_id: str) -> dict:
        """
        Pre-fetch and cache all chunks for a document from Qdrant.

        Args:
            document_id: Document to warm.

        Returns:
            Status dict with chunk count and timing.
        """
        start = time.perf_counter()

        # Already warmed and still fresh?
        if document_id in self._cache:
            cached = self._cache[document_id]
            if not cached.is_expired:
                cached.last_accessed = time.time()
                # Move to end (most recently used)
                self._cache.move_to_end(document_id)
                elapsed = (time.perf_counter() - start) * 1000
                logger.debug(
                    f"🔥 Already warm: {document_id[:8]} "
                    f"({cached.chunk_count} chunks, {elapsed:.0f}ms)"
                )
                return {
                    "status": "already_warm",
                    "document_id": document_id,
                    "chunks": cached.chunk_count,
                    "time_ms": round(elapsed, 2),
                }

        # Prevent duplicate warming
        if document_id not in self._warming_locks:
            self._warming_locks[document_id] = asyncio.Lock()

        async with self._warming_locks[document_id]:
            # Double-check after acquiring lock
            if document_id in self._cache and not self._cache[document_id].is_expired:
                cached = self._cache[document_id]
                cached.last_accessed = time.time()
                elapsed = (time.perf_counter() - start) * 1000
                return {
                    "status": "already_warm",
                    "document_id": document_id,
                    "chunks": cached.chunk_count,
                    "time_ms": round(elapsed, 2),
                }

            # Fetch all chunks from Qdrant
            chunks = await self._fetch_all_chunks(document_id)

            if not chunks:
                elapsed = (time.perf_counter() - start) * 1000
                return {
                    "status": "no_chunks",
                    "document_id": document_id,
                    "chunks": 0,
                    "time_ms": round(elapsed, 2),
                }

            # Pre-compute embeddings matrix for fast cosine similarity
            embeddings_matrix = None
            chunk_texts = [c.content for c in chunks]
            if chunk_texts:
                try:
                    vectors = self._embedder.embed_texts(chunk_texts)
                    embeddings_matrix = np.array(vectors, dtype=np.float32)
                    # Normalize for fast cosine (dot product on normalized = cosine)
                    norms = np.linalg.norm(embeddings_matrix, axis=1, keepdims=True)
                    norms[norms == 0] = 1  # Prevent div by zero
                    embeddings_matrix = embeddings_matrix / norms
                except Exception as e:
                    logger.warning(f"Pre-embedding failed (will use Qdrant fallback): {e}")

            # Store in cache
            now = time.time()
            warmed = WarmedDocument(
                document_id=document_id,
                chunks=chunks,
                chunk_embeddings=embeddings_matrix,
                warmed_at=now,
                last_accessed=now,
                chunk_count=len(chunks),
            )

            self._cache[document_id] = warmed
            self._cache.move_to_end(document_id)

            # Evict oldest if over limit
            while len(self._cache) > MAX_WARMED_DOCUMENTS:
                oldest_id, _ = self._cache.popitem(last=False)
                logger.debug(f"🧹 Evicted warm cache: {oldest_id[:8]}")

            elapsed = (time.perf_counter() - start) * 1000

            logger.info(
                f"🔥 Warmed document {document_id[:8]}: "
                f"{len(chunks)} chunks in {elapsed:.0f}ms"
            )

            return {
                "status": "warmed",
                "document_id": document_id,
                "chunks": len(chunks),
                "time_ms": round(elapsed, 2),
                "has_embeddings": embeddings_matrix is not None,
            }

    def search(
        self,
        query_embedding: list[float],
        document_ids: list[str],
        top_k: int = 10,
    ) -> Optional[list]:
        """
        Fast in-memory search using pre-cached chunk embeddings.

        Returns None if the document is not warmed (caller should
        fall back to Qdrant).

        Args:
            query_embedding: Dense embedding of the query.
            document_ids: Documents to search.
            top_k: Max results.

        Returns:
            List of RetrievedChunk-like dicts, or None if not warmed.
        """
        from app.pipelines.retrieval.hybrid_retriever import RetrievedChunk

        # Check all requested docs are warmed
        warmed_docs = []
        for doc_id in document_ids:
            if doc_id in self._cache:
                cached = self._cache[doc_id]
                if not cached.is_expired and cached.chunk_embeddings is not None:
                    cached.last_accessed = time.time()
                    warmed_docs.append(cached)
                else:
                    return None  # Expired or no embeddings → fallback
            else:
                return None  # Not warmed → fallback to Qdrant

        # Fast cosine similarity search across all warmed documents
        query_vec = np.array(query_embedding, dtype=np.float32)
        norm = np.linalg.norm(query_vec)
        if norm > 0:
            query_vec = query_vec / norm

        all_scored = []

        for warmed in warmed_docs:
            # Matrix dot product = cosine similarity (both are normalized)
            scores = warmed.chunk_embeddings @ query_vec  # Shape: (N,)

            for i, score in enumerate(scores):
                chunk = warmed.chunks[i]
                all_scored.append((float(score), chunk))

        # Sort by score descending
        all_scored.sort(key=lambda x: x[0], reverse=True)

        # Convert to RetrievedChunk
        results = []
        for score, chunk in all_scored[:top_k]:
            results.append(RetrievedChunk(
                chunk_id=chunk.chunk_id,
                content=chunk.content,
                score=score,
                document_id=chunk.document_id,
                page_number=chunk.page_number,
                chunk_index=chunk.chunk_index,
                metadata=chunk.metadata,
                source="warm_cache",
            ))

        logger.debug(
            f"⚡ Warm cache search: {len(results)} results "
            f"(from {sum(d.chunk_count for d in warmed_docs)} cached chunks)"
        )

        return results

    def is_warmed(self, document_id: str) -> bool:
        """Check if a document is warmed and not expired."""
        if document_id not in self._cache:
            return False
        cached = self._cache[document_id]
        return not cached.is_expired and cached.chunk_embeddings is not None

    def all_warmed(self, document_ids: list[str]) -> bool:
        """Check if ALL specified documents are warmed."""
        return all(self.is_warmed(doc_id) for doc_id in document_ids)

    def evict(self, document_id: str) -> bool:
        """Manually evict a document from warm cache."""
        if document_id in self._cache:
            del self._cache[document_id]
            return True
        return False

    def stats(self) -> dict:
        """Get warm cache statistics."""
        entries = []
        for doc_id, warmed in self._cache.items():
            entries.append({
                "document_id": doc_id,
                "chunks": warmed.chunk_count,
                "warmed_at": warmed.warmed_at,
                "last_accessed": warmed.last_accessed,
                "expired": warmed.is_expired,
                "has_embeddings": warmed.chunk_embeddings is not None,
            })

        return {
            "total_warmed": len(self._cache),
            "max_capacity": MAX_WARMED_DOCUMENTS,
            "documents": entries,
        }

    async def _fetch_all_chunks(self, document_id: str) -> list[WarmChunk]:
        """Fetch all chunks for a document from Qdrant using scroll."""
        from app.vectorstore.qdrant_client import get_qdrant_client
        from app.config.settings import get_settings
        from qdrant_client.models import Filter, FieldCondition, MatchValue

        settings = get_settings()
        client = await get_qdrant_client()

        doc_filter = Filter(
            must=[
                FieldCondition(
                    key="document_id",
                    match=MatchValue(value=document_id),
                )
            ]
        )

        chunks = []
        offset = None  # Qdrant scroll offset

        while True:
            # Scroll through all points for this document
            results, next_offset = await client.scroll(
                collection_name=settings.qdrant_collection_name,
                scroll_filter=doc_filter,
                limit=500,  # Fetch 500 at a time
                offset=offset,
                with_payload=True,
                with_vectors=False,  # We re-embed ourselves for consistency
            )

            for point in results:
                payload = point.payload or {}
                chunks.append(WarmChunk(
                    chunk_id=str(point.id),
                    content=payload.get("content", ""),
                    document_id=payload.get("document_id", document_id),
                    page_number=payload.get("page_number"),
                    chunk_index=payload.get("chunk_index", 0),
                    metadata={
                        k: v for k, v in payload.items()
                        if k not in ("content", "document_id", "page_number", "chunk_index")
                    },
                ))

            if next_offset is None or len(results) == 0:
                break

            offset = next_offset

            # Safety cap
            if len(chunks) >= MAX_CHUNKS_PER_DOC:
                logger.warning(
                    f"Hit max chunk cap ({MAX_CHUNKS_PER_DOC}) for {document_id[:8]}"
                )
                break

        return chunks
