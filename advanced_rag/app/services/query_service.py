"""
Query Service — top-level orchestrator for all query operations.
Cache check → Processing guard → Multi-Agent Pipeline → Cache store.
Supports multi-document filtering via document_ids.

NOW USES: Multi-agent Orchestrator (Router → Reasoning → Retrieval → Synthesis → Validator)
BEFORE:   Monolithic GenerationPipeline (single step)
"""

import time
import json
from typing import Optional, AsyncIterator

from loguru import logger

from app.graph.rag_graph import RAGGraphRunner
from app.agents.agent_context import AgentContext
from app.cache.semantic_cache import SemanticCache
from app.api.v1.schemas.response import RAGResponse, Citation


class QueryService:
    """
    Orchestrates the complete query flow:

    1. Check if queried documents are still processing → return status message
    2. Check semantic cache (CAG)
    3. Run multi-agent orchestrator (Router → Reasoning → Retrieval → Synthesis → Validator)
    4. Store result in cache
    5. Return response
    """

    def __init__(self):
        self.orchestrator = RAGGraphRunner()
        self.cache = SemanticCache()

    async def _check_documents_processing(
        self, document_ids: Optional[list[str]]
    ) -> Optional[str]:
        """
        Check whether any of the specified documents are still being processed.
        Returns a human-readable status message, or None if all docs are ready
        (or no document_ids were specified).
        """
        if not document_ids:
            return None

        try:
            from app.db.database import AsyncSessionLocal
            from app.db.models import Document
            from sqlalchemy import select

            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(Document).where(Document.id.in_(document_ids))
                )
                docs = result.scalars().all()

            if not docs:
                return None

            # Check each document status
            processing_docs = []
            pending_docs = []
            failed_docs = []

            for doc in docs:
                if doc.status == "processing":
                    completed = doc.chunks_completed or 0
                    total = doc.total_chunks or "?"
                    processing_docs.append(f"'{doc.name}' ({completed}/{total} chunks)")
                elif doc.status == "pending":
                    pending_docs.append(f"'{doc.name}'")
                elif doc.status == "failed":
                    failed_docs.append(f"'{doc.name}': {doc.error_message or 'Unknown error'}")

            messages = []
            if processing_docs:
                messages.append(
                    f"⏳ Processing: {', '.join(processing_docs)}"
                )
            if pending_docs:
                messages.append(
                    f"⏳ Queued: {', '.join(pending_docs)}"
                )
            if failed_docs:
                messages.append(
                    f"❌ Failed: {', '.join(failed_docs)}"
                )

            if messages:
                return (
                    " | ".join(messages) +
                    " — Please wait for processing to complete before querying."
                )

        except Exception as e:
            logger.warning(f"Could not check document status: {e}")

        return None

    async def query(
        self,
        query: str,
        document_id: Optional[str] = None,
        document_ids: Optional[list[str]] = None,
        top_k: int = 10,
        use_reasoning: bool = True,
        use_cache: bool = True,
        history_context: Optional[str] = None,
    ) -> RAGResponse:
        """
        Execute a full RAG query via the multi-agent orchestrator.

        Args:
            query: User's question.
            document_id: Single doc scope (backward compat).
            document_ids: Multi-doc scope (preferred).
            top_k: Max chunks to retrieve.
            use_reasoning: Enable reasoning-first pipeline.
            use_cache: Check/store in semantic cache.

        Returns:
            RAGResponse with answer, citations, and performance metrics.
        """
        start = time.perf_counter()

        # Normalize: single → list
        if document_id and not document_ids:
            document_ids = [document_id]

        # ── Step 1: Guard — check if documents are still processing ───────
        processing_msg = await self._check_documents_processing(document_ids)
        if processing_msg:
            logger.info(f"🚧 Query blocked — documents still processing: {document_ids}")
            return RAGResponse(
                query=query,
                answer=processing_msg,
                citations=[],
                retrieval_time_ms=0,
                generation_time_ms=0,
                total_time_ms=0,
                from_cache=False,
                document_id=document_ids[0] if document_ids and len(document_ids) == 1 else None,
                document_ids=document_ids,
            )

        # ── Step 2: Check semantic cache ──────────────────────────────────
        cache_doc_key = (
            ",".join(sorted(document_ids)) if document_ids else None
        )
        if use_cache:
            try:
                cached = await self.cache.lookup(query, cache_doc_key)
                if cached:
                    logger.info(f"⚡ Cache hit: {query[:60]}")
                    return cached
            except Exception as e:
                logger.warning(f"Cache lookup failed, proceeding without cache: {e}")

        # ── Step 3: Run orchestrator ──────────────────────────────────────
        context = await self.orchestrator.run(
            query=query,
            document_ids=document_ids,
            top_k=top_k,
            use_reasoning=use_reasoning,
            use_cache=use_cache,
            history_context=history_context,
        )

        # ── Step 4: Convert AgentContext → RAGResponse ────────────────────
        response = self._context_to_response(context, query, document_ids)

        # ── Step 5: Store in cache  ────────────────────────────────────────
        if use_cache and response.answer:
            try:
                await self.cache.store(query, cache_doc_key, response)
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
        document_ids: Optional[list[str]] = None,
        top_k: int = 10,
    ) -> AsyncIterator[dict]:
        """
        Execute a streaming RAG query via the multi-agent orchestrator.

        Yields event dicts with types: "thinking", "text", "done".
        The frontend can render thinking steps and stream the answer.
        """
        # Normalize: single → list
        if document_id and not document_ids:
            document_ids = [document_id]

        # Guard check for streaming
        processing_msg = await self._check_documents_processing(document_ids)
        if processing_msg:
            yield {"type": "text", "data": processing_msg}
            yield {"type": "done", "data": {"status": "blocked"}}
            return

        # Stream from orchestrator
        async for event in self.orchestrator.run_stream(
            query=query,
            document_ids=document_ids,
            top_k=top_k,
        ):
            yield event

    def _context_to_response(
        self,
        context: AgentContext,
        query: str,
        document_ids: Optional[list[str]],
    ) -> RAGResponse:
        """Convert an AgentContext to the existing RAGResponse format."""
        # Build Citation objects from context citations
        citations = []
        for c in context.citations:
            try:
                citations.append(Citation(
                    document_id=c.get("document_id", ""),
                    document_name=c.get("document_name", "Unknown"),
                    chunk_text=c.get("chunk_text", ""),
                    page_number=c.get("page_number"),
                    score=c.get("score", 0),
                ))
            except Exception:
                pass

        # Build thinking steps for response metadata
        thinking_steps = [
            {
                "agent": s.agent,
                "step": s.step,
                "icon": s.icon,
                "elapsed_ms": s.elapsed_ms,
                "provider": s.provider,
                "model": s.model,
            }
            for s in context.thinking_steps
        ]

        return RAGResponse(
            query=query,
            answer=context.answer,
            citations=citations,
            retrieval_time_ms=round(context.retrieval_time_ms, 2),
            generation_time_ms=round(context.generation_time_ms, 2),
            total_time_ms=round(context.total_time_ms, 2),
            from_cache=False,
            document_id=document_ids[0] if document_ids and len(document_ids) == 1 else None,
            document_ids=document_ids,
            confidence_score=context.confidence_score,
            confidence_level=context.confidence_level,
            thinking_steps=thinking_steps,
        )
