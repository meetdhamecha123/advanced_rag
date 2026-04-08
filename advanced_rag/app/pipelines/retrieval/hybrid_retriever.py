"""
Hybrid Retriever — Dense + Sparse fusion search via Qdrant.
Runs both dense (semantic) and sparse (BM25) search in a single Qdrant query.
Supports document-level filtering by document_id.
"""

from typing import Optional
from dataclasses import dataclass, field

from loguru import logger
from qdrant_client.models import (
    Filter,
    FieldCondition,
    MatchValue,
    SearchParams,
    NamedVector,
    NamedSparseVector,
    SparseVector,
    Prefetch,
    FusionQuery,
    Fusion,
    QueryResponse,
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

    async def retrieve(
        self,
        query: str,
        top_k: int = 20,
        document_id: Optional[str] = None,
    ) -> list[RetrievedChunk]:
        """
        Run hybrid dense + sparse search with RRF fusion.
        
        Args:
            query: Search query string.
            top_k: Maximum results to return.
            document_id: Optional filter to scope search to a single document.
            
        Returns:
            List of RetrievedChunk sorted by fusion score.
        """
        client = await get_qdrant_client()

        # Build filter
        query_filter = None
        if document_id:
            query_filter = Filter(
                must=[
                    FieldCondition(
                        key="document_id",
                        match=MatchValue(value=document_id),
                    )
                ]
            )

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
            document_id=document_id,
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
