"""
Query Service — top-level orchestrator for all query operations.
Cache check → Processing guard → Retrieval → Generation → Cache store.
"""

import time
from typing import Optional, AsyncIterator

from loguru import logger

from app.pipelines.generation.pipeline import GenerationPipeline
from app.cache.semantic_cache import SemanticCache
from app.api.v1.schemas.response import RAGResponse


class QueryService:
    """
    Orchestrates the complete query flow:

    1. Check if queried document is still processing → return status message
    2. Check semantic cache (CAG)
    3. Run generation pipeline (reasoning → retrieve → generate)
    4. Store result in cache
    5. Return response
    """

    def __init__(self):
        self.generation_pipeline = GenerationPipeline()
        self.cache = SemanticCache()

    async def _check_document_processing(
        self, document_id: Optional[str]
    ) -> Optional[str]:
        """
        If a specific document_id is queried, check whether it's still
        being processed. Returns a human-readable status message, or None
        if the document is ready (or no document_id was specified).
        """
        if not document_id:
            return None

        try:
            from app.db.database import AsyncSessionLocal
            from app.db.models import Document
            from sqlalchemy import select

            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(Document).where(Document.id == document_id)
                )
                doc = result.scalar_one_or_none()

            if not doc:
                return None

            if doc.status == "processing":
                completed = doc.chunks_completed or 0
                total = doc.total_chunks or "?"
                pages = doc.page_count or "?"

                remaining = (
                    (doc.total_chunks - completed)
                    if doc.total_chunks
                    else "?"
                )

                return (
                    f"⏳ Document '{doc.name}' is still being processed. "
                    f"Progress: {completed}/{total} chunks vectorized "
                    f"({remaining} remaining). "
                    f"Pages: {pages}. "
                    f"Please wait for processing to complete before querying."
                )

            if doc.status == "pending":
                return (
                    f"⏳ Document '{doc.name}' is queued for processing. "
                    f"It has not started vectorization yet. "
                    f"Please wait a moment and try again."
                )

            if doc.status == "failed":
                return (
                    f"❌ Document '{doc.name}' failed during processing. "
                    f"Error: {doc.error_message or 'Unknown error'}. "
                    f"Please re-upload or use the retry endpoint."
                )

        except Exception as e:
            logger.warning(f"Could not check document status: {e}")

        return None

    async def query(
        self,
        query: str,
        document_id: Optional[str] = None,
        top_k: int = 10,
        use_reasoning: bool = True,
        use_cache: bool = True,
    ) -> RAGResponse:
        """
        Execute a full RAG query with semantic caching.

        Args:
            query: User's question.
            document_id: Scope to a specific document.
            top_k: Max chunks to retrieve.
            use_reasoning: Enable reasoning-first pipeline.
            use_cache: Check/store in semantic cache.

        Returns:
            RAGResponse with answer, citations, and performance metrics.
        """
        start = time.perf_counter()

        # ── Step 1: Guard — check if document is still processing ─────────
        processing_msg = await self._check_document_processing(document_id)
        if processing_msg:
            logger.info(f"🚧 Query blocked — document still processing: {document_id}")
            return RAGResponse(
                query=query,
                answer=processing_msg,
                citations=[],
                retrieval_time_ms=0,
                generation_time_ms=0,
                total_time_ms=0,
                from_cache=False,
                document_id=document_id,
            )

        # ── Step 2: Check semantic cache ──────────────────────────────────
        if use_cache:
            try:
                cached = await self.cache.lookup(query, document_id)
                if cached:
                    logger.info(f"⚡ Cache hit: {query[:60]}")
                    return cached
            except Exception as e:
                logger.warning(f"Cache lookup failed, proceeding without cache: {e}")

        # ── Step 3: Run generation pipeline ───────────────────────────────
        response = await self.generation_pipeline.generate(
            query=query,
            document_id=document_id,
            top_k=top_k,
            use_reasoning=use_reasoning,
        )

        # ── Step 4: Store in cache ────────────────────────────────────────
        if use_cache and response.answer:
            try:
                await self.cache.store(query, document_id, response)
            except Exception as e:
                logger.warning(f"Cache store failed: {e}")

        total_ms = (time.perf_counter() - start) * 1000
        response.total_time_ms = round(total_ms, 2)

        logger.info(f"🔍 Query done ({total_ms:.0f}ms): {query[:60]}")

        return response

    async def query_stream(
        self,
        query: str,
        document_id: Optional[str] = None,
        top_k: int = 10,
    ) -> AsyncIterator[str]:
        """
        Execute a streaming RAG query.
        Also checks if document is still processing before streaming.

        Yields:
            Text chunks from Gemini streaming response.
        """
        # Guard check for streaming too
        processing_msg = await self._check_document_processing(document_id)
        if processing_msg:
            async def _processing_stream():
                yield processing_msg
            return _processing_stream()

        async def _stream():
            async for chunk in self.generation_pipeline.generate_stream(
                query=query,
                document_id=document_id,
                top_k=top_k,
            ):
                yield chunk

        return _stream()
