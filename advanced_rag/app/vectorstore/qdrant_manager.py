"""
Qdrant Manager — collection CRUD, schema management, point operations.
Handles creating collections, upserting points, deleting by document, and searching.
"""

from typing import Optional
from loguru import logger

from qdrant_client import models
from qdrant_client.models import (
    Distance,
    VectorParams,
    SparseVectorParams,
    SparseIndexParams,
    PointStruct,
    Filter,
    FieldCondition,
    MatchValue,
)

from app.config.settings import get_settings
from app.vectorstore.qdrant_client import get_qdrant_client


class QdrantManager:
    """
    Manages Qdrant collections and point operations.
    Owns all collection mutations — the single source of truth for schema.
    """

    def __init__(self):
        self.settings = get_settings()
        self.collection_name = self.settings.qdrant_collection_name

    async def ensure_collection(self) -> bool:
        """
        Create the collection if it doesn't exist.
        Sets up both dense and sparse vector indexes for hybrid search.

        Returns True when the collection was CREATED OR RECREATED — i.e. it is now
        empty and any document previously marked "indexed" has lost its vectors.
        Callers (startup) use this to re-ingest, otherwise documents keep showing a
        green "indexed" badge while retrieval over them silently returns nothing.
        """
        client = await get_qdrant_client()
        collections = await client.get_collections()
        existing = [c.name for c in collections.collections]

        if self.collection_name in existing:
            # ── Dimension mismatch guard ──────────────────────────────────
            # If the collection exists but was created with a different vector
            # dimension (e.g. after switching embedding models), delete and
            # recreate it so upserts don't fail with "Vector dimension error".
            info = await client.get_collection(self.collection_name)
            try:
                stored_dim = info.config.params.vectors["dense"].size
                expected_dim = self.settings.qdrant_dense_vector_size
                if stored_dim != expected_dim:
                    logger.warning(
                        f"⚠️  Dimension mismatch in '{self.collection_name}': "
                        f"stored={stored_dim}, configured={expected_dim}. "
                        f"DELETING the collection and ALL its vectors — every indexed "
                        f"document must be re-ingested."
                    )
                    await client.delete_collection(self.collection_name)
                    # Fall through to creation below
                else:
                    logger.info(
                        f"Qdrant collection '{self.collection_name}' already exists "
                        f"(dim={stored_dim} ✓)"
                    )
                    return False
            except (KeyError, TypeError, AttributeError):
                # Can't read dim — safer to leave the collection as-is
                logger.info(f"Qdrant collection '{self.collection_name}' already exists")
                return False

        logger.info(f"Creating Qdrant collection '{self.collection_name}'")

        await client.create_collection(
            collection_name=self.collection_name,
            vectors_config={
                "dense": VectorParams(
                    size=self.settings.qdrant_dense_vector_size,
                    distance=Distance.COSINE,
                    on_disk=self.settings.qdrant_on_disk,
                ),
            },
            sparse_vectors_config={
                "sparse": SparseVectorParams(
                    index=SparseIndexParams(on_disk=self.settings.qdrant_on_disk),
                ),
            },
        )

        # Create payload index for document_id filtering
        await client.create_payload_index(
            collection_name=self.collection_name,
            field_name="document_id",
            field_schema=models.PayloadSchemaType.KEYWORD,
        )

        logger.info(
            f"Collection '{self.collection_name}' created with dense + sparse vectors"
        )
        return True

    async def upsert_chunks(
        self,
        chunk_ids: list[str],
        dense_vectors: list[list[float]],
        sparse_vectors: list[tuple[list[int], list[float]]],
        payloads: list[dict],
    ) -> None:
        """
        Upsert chunks with both dense and sparse vectors.
        
        Args:
            chunk_ids: Unique IDs for each chunk.
            dense_vectors: Dense embedding vectors.
            sparse_vectors: List of (indices, values) tuples for sparse vectors.
            payloads: Metadata payloads for each chunk.
        """
        client = await get_qdrant_client()

        points = []
        for i, chunk_id in enumerate(chunk_ids):
            sparse_indices, sparse_values = sparse_vectors[i]

            point = PointStruct(
                id=chunk_id,
                vector={
                    "dense": dense_vectors[i],
                    "sparse": models.SparseVector(
                        indices=sparse_indices,
                        values=sparse_values,
                    ),
                },
                payload=payloads[i],
            )
            points.append(point)

        # Upsert in batches
        batch_size = 100
        for batch_start in range(0, len(points), batch_size):
            batch = points[batch_start : batch_start + batch_size]
            await client.upsert(
                collection_name=self.collection_name,
                points=batch,
            )

        logger.info(f"Upserted {len(points)} points to Qdrant")

    async def delete_by_document(self, document_id: str) -> int:
        """
        Delete all chunks belonging to a document.
        Returns the estimated number of deleted points.
        """
        client = await get_qdrant_client()

        # Count before delete
        count_before = await self._count_by_document(document_id)

        await client.delete(
            collection_name=self.collection_name,
            points_selector=models.FilterSelector(
                filter=Filter(
                    must=[
                        FieldCondition(
                            key="document_id",
                            match=MatchValue(value=document_id),
                        )
                    ]
                )
            ),
        )

        logger.info(f"Deleted ~{count_before} points for document {document_id}")
        return count_before

    async def count_by_documents(self, document_ids: list[str]) -> dict[str, int]:
        """Exact point count per document_id — the check for "is this document actually
        retrievable?". A document can be marked `indexed` in SQL while holding zero
        vectors (the collection was recreated, or its points were deleted), and nothing
        else in the system notices: retrieval just returns nothing.

        Missing/erroring ids come back as 0 rather than raising, so a single bad id can
        never break a reconciliation sweep.
        """
        counts: dict[str, int] = {}
        for doc_id in document_ids:
            try:
                counts[doc_id] = await self._count_by_document(doc_id)
            except Exception as e:
                logger.warning(f"Vector count failed for {doc_id[:8]}: {e}")
                counts[doc_id] = 0
        return counts

    async def _count_by_document(self, document_id: str) -> int:
        """Count points belonging to a document."""
        client = await get_qdrant_client()
        result = await client.count(
            collection_name=self.collection_name,
            count_filter=Filter(
                must=[
                    FieldCondition(
                        key="document_id",
                        match=MatchValue(value=document_id),
                    )
                ]
            ),
        )
        return result.count

    async def collection_info(self) -> dict:
        """Get collection stats."""
        client = await get_qdrant_client()
        info = await client.get_collection(self.collection_name)
        return {
            "name": self.collection_name,
            "points_count": info.points_count,
            "vectors_count": info.vectors_count,
            "status": str(info.status),
        }
