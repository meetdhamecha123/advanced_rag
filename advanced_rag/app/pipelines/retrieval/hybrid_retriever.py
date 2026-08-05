"""
Hybrid Retriever — Dense + Sparse fusion search via Qdrant.
Runs both dense (semantic) and sparse (BM25) search in a single Qdrant query.
Supports multi-document filtering via document_ids.
"""

from typing import Optional
from dataclasses import dataclass, field

from loguru import logger
# Import ONLY what this module uses. `NamedVector`, `NamedSparseVector`, `SearchParams`
# and `QueryResponse` were imported but never referenced — and qdrant-client dropped
# `NamedVector` in a later release, so the dead import crashed the API at startup
# ("ImportError: cannot import name 'NamedVector'") the first time the image was rebuilt
# against a fresh dependency set. requirements.txt pins `qdrant-client>=1.11.0` with no
# upper bound, so any rebuild can pick up such a change; removing the unused names is the
# correct fix rather than pinning the library back to an old version.
from qdrant_client.models import (
    Filter,
    FieldCondition,
    MatchValue,
    MatchAny,
    SparseVector,
    Prefetch,
    FusionQuery,
    Fusion,
)

from app.config.settings import get_settings
from app.vectorstore.qdrant_client import get_qdrant_client
from app.vectorstore.embedder import Embedder
from app.vectorstore.sparse_encoder import SparseEncoder


@dataclass
class RetrievedChunk:
    """A single retrieved chunk with score and metadata."""
    chunk_id: str
    content: str
    score: float
    document_id: str
    page_number: Optional[int] = None
    chunk_index: int = 0
    metadata: dict = field(default_factory=dict)
    source: str = "hybrid"  # hybrid | page_index | cache


class HybridRetriever:
    """
    Retrieves chunks using Qdrant hybrid search (dense + sparse fusion).
    Uses Reciprocal Rank Fusion (RRF) to combine dense and sparse results.
    """

    def __init__(self):
        self.settings = get_settings()
        self.embedder = Embedder()
        self.sparse_encoder = SparseEncoder()
        self.collection_name = self.settings.qdrant_collection_name

    def _build_document_filter(
        self,
        document_ids: Optional[list[str]] = None,
    ) -> Optional[Filter]:
        """Build a Qdrant filter for document ID(s).

        None means "no scope given" → search everything. An EMPTY list is different:
        it means the user explicitly selected zero documents, and is handled by the
        caller (which returns no results) rather than here — never treat it as
        "unfiltered", which would search every document in the collection.
        """
        if document_ids is None or not document_ids:
            return None

        if len(document_ids) == 1:
            # Single doc → MatchValue (more efficient)
            return Filter(
                must=[
                    FieldCondition(
                        key="document_id",
                        match=MatchValue(value=document_ids[0]),
                    )
                ]
            )

        # Multiple docs → MatchAny
        return Filter(
            must=[
                FieldCondition(
                    key="document_id",
                    match=MatchAny(any=document_ids),
                )
            ]
        )

    async def retrieve(
        self,
        query: str,
        top_k: int = 20,
        document_id: Optional[str] = None,
        document_ids: Optional[list[str]] = None,
    ) -> list[RetrievedChunk]:
        """
        Run hybrid dense + sparse search with RRF fusion.
        
        Args:
            query: Search query string.
            top_k: Maximum results to return.
            document_id: Optional single-doc filter (backward compat).
            document_ids: Optional multi-doc filter (preferred).
            
        Returns:
            List of RetrievedChunk sorted by fusion score.
        """
        # An EXPLICIT empty selection means "no documents are selected" — retrieve
        # nothing. Falling through would build no filter and search the whole
        # collection, i.e. answer from documents the user did not select.
        if document_ids is not None and len(document_ids) == 0 and not document_id:
            logger.info("Hybrid retrieval skipped — no documents selected")
            return []

        client = await get_qdrant_client()

        # Normalize: single document_id → document_ids
        if document_id and not document_ids:
            document_ids = [document_id]

        # Build filter
        query_filter = self._build_document_filter(document_ids)

        # Generate query vectors
        dense_vector = self.embedder.embed_query(query)
        sparse_indices, sparse_values = self.sparse_encoder.encode_for_qdrant(query)

        # Hybrid search using Qdrant's prefetch + fusion
        try:
            results = await client.query_points(
                collection_name=self.collection_name,
                prefetch=[
                    # Dense search prefetch
                    Prefetch(
                        query=dense_vector,
                        using="dense",
                        limit=top_k * 2,
                        filter=query_filter,
                    ),
                    # Sparse search prefetch
                    Prefetch(
                        query=SparseVector(
                            indices=sparse_indices,
                            values=sparse_values,
                        ),
                        using="sparse",
                        limit=top_k * 2,
                        filter=query_filter,
                    ),
                ],
                query=FusionQuery(fusion=Fusion.RRF),
                limit=top_k,
            )
        except Exception as e:
            logger.error(f"Hybrid search failed: {e}")
            # Fallback to dense-only search
            return await self._dense_only_search(
                dense_vector, top_k, query_filter
            )

        chunks = self._parse_results(results)

        logger.info(
            f"Hybrid retrieval: {len(chunks)} chunks",
            query=query[:80],
            document_ids=document_ids,
        )

        return chunks

    async def _dense_only_search(
        self,
        dense_vector: list[float],
        top_k: int,
        query_filter: Optional[Filter],
    ) -> list[RetrievedChunk]:
        """Fallback: dense-only search if hybrid fails."""
        client = await get_qdrant_client()
        logger.warning("Falling back to dense-only search")

        results = await client.query_points(
            collection_name=self.collection_name,
            query=dense_vector,
            using="dense",
            limit=top_k,
            query_filter=query_filter,
        )

        return self._parse_results(results)

    def _parse_results(self, results) -> list[RetrievedChunk]:
        """Convert Qdrant response to RetrievedChunk objects."""
        chunks = []
        for point in results.points:
            payload = point.payload or {}
            chunks.append(RetrievedChunk(
                chunk_id=str(point.id),
                content=payload.get("content", ""),
                score=point.score if point.score else 0.0,
                document_id=payload.get("document_id", ""),
                page_number=payload.get("page_number"),
                chunk_index=payload.get("chunk_index", 0),
                metadata={
                    k: v for k, v in payload.items()
                    if k not in ("content", "document_id", "page_number", "chunk_index")
                },
                source="hybrid",
            ))
        return chunks
