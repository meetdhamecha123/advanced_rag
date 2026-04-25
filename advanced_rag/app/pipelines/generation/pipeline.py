"""
Generation Pipeline — orchestrates reasoning → retrieval → synthesis.
Optionally decomposes queries, runs parallel sub-query retrieval,
aggregates results, and synthesizes a final answer with citations.
"""

import time
from typing import Optional, AsyncIterator

from loguru import logger

from app.pipelines.retrieval.pipeline import RetrievalPipeline
from app.pipelines.retrieval.hybrid_retriever import RetrievedChunk
from app.pipelines.generation.answer_synthesizer import AnswerSynthesizer
from app.pipelines.generation.citation_builder import CitationBuilder
from app.pipelines.generation.confidence_scorer import ConfidenceScorer
from app.reasoning.query_decomposer import QueryDecomposer
from app.reasoning.chain_of_thought import ChainOfThought, ReasoningTrace
from app.reasoning.sub_query_handler import SubQueryHandler
from app.reasoning.answer_aggregator import AnswerAggregator
from app.api.v1.schemas.response import RAGResponse, Citation


class GenerationPipeline:
    """
    Full generation orchestrator:
    
    1. Reasoning trace (analyze query intent)
    2. Query decomposition (break complex queries)
    3. Retrieval (parallel hybrid + page index per sub-query)
    4. Aggregation (merge + dedup sub-query results)
    5. Synthesis (Gemini grounded answer generation)
    6. Citation building (source attribution)
    """

    def __init__(self):
        self.retrieval_pipeline = RetrievalPipeline()
        self.synthesizer = AnswerSynthesizer()
        self.citation_builder = CitationBuilder()
        self.decomposer = QueryDecomposer()
        self.cot = ChainOfThought()
        self.sub_query_handler = SubQueryHandler()
        self.aggregator = AnswerAggregator()
        self.confidence_scorer = ConfidenceScorer()

    async def generate(
        self,
        query: str,
        document_id: Optional[str] = None,
        document_ids: Optional[list[str]] = None,
        top_k: int = 10,
        use_reasoning: bool = True,
    ) -> RAGResponse:
        """
        Run the full generation pipeline (non-streaming).
        
        Args:
            query: User question.
            document_id: Single document scope (backward compat).
            document_ids: Multi-document scope (preferred).
            top_k: Max context chunks.
            use_reasoning: Enable reasoning-first decomposition.
            
        Returns:
            RAGResponse with answer, citations, and metadata.
        """
        total_start = time.perf_counter()
        reasoning_trace: Optional[ReasoningTrace] = None
        sub_queries: Optional[list[str]] = None

        # Normalize: single → list
        if document_id and not document_ids:
            document_ids = [document_id]

        # ── Step 1: Reasoning (optional) ──────────────────────────────────
        if use_reasoning:
            reasoning_trace = await self.cot.reason(query, document_id)

        # ── Step 2: Decompose or direct retrieve ─────────────────────────
        if use_reasoning and reasoning_trace and reasoning_trace.sub_queries:
            sub_queries = reasoning_trace.sub_queries
        else:
            # Try LLM decomposition for complex queries
            sub_queries = await self.decomposer.decompose(query)

        # ── Step 3: Retrieval ─────────────────────────────────────────────
        retrieval_start = time.perf_counter()

        if len(sub_queries) > 1:
            # Parallel sub-query retrieval
            async def retrieval_fn(sq, doc_id):
                return await self.retrieval_pipeline.retrieve(
                    query=sq, top_k=top_k, document_ids=document_ids or ([doc_id] if doc_id else None)
                )

            sub_results = await self.sub_query_handler.execute(
                sub_queries=sub_queries,
                retrieval_fn=retrieval_fn,
                document_id=document_ids[0] if document_ids else document_id,
            )
            chunks = self.aggregator.aggregate(sub_results, max_chunks=top_k)
        else:
            # Single query retrieval
            chunks = await self.retrieval_pipeline.retrieve(
                query=query, top_k=top_k, document_ids=document_ids
            )

        retrieval_ms = (time.perf_counter() - retrieval_start) * 1000

        # ── Step 4: Synthesis ─────────────────────────────────────────────
        gen_start = time.perf_counter()
        answer = await self.synthesizer.synthesize(query=query, chunks=chunks)
        gen_ms = (time.perf_counter() - gen_start) * 1000

        # ── Step 5: Build citations ───────────────────────────────────────
        citations = self.citation_builder.build_citations(chunks)

        # ── Step 6: Confidence scoring ────────────────────────────────────
        confidence = self.confidence_scorer.score(chunks, answer=answer)

        total_ms = (time.perf_counter() - total_start) * 1000

        logger.info(
            f"Generation complete in {total_ms:.0f}ms",
            retrieval_ms=f"{retrieval_ms:.0f}",
            generation_ms=f"{gen_ms:.0f}",
            chunks_used=len(chunks),
            citations=len(citations),
            confidence=f"{confidence.score:.3f} ({confidence.level})",
        )

        return RAGResponse(
            answer=answer,
            citations=citations,
            query=query,
            document_id=document_ids[0] if document_ids and len(document_ids) == 1 else document_id,
            document_ids=document_ids,
            from_cache=False,
            retrieval_strategy="hybrid",
            retrieval_time_ms=round(retrieval_ms, 2),
            generation_time_ms=round(gen_ms, 2),
            total_time_ms=round(total_ms, 2),
            reasoning_trace=(
                [reasoning_trace.raw_trace] if reasoning_trace and reasoning_trace.raw_trace else None
            ),
            sub_queries=sub_queries if sub_queries and len(sub_queries) > 1 else None,
            confidence_score=confidence.score,
            confidence_level=confidence.level,
            hallucination_risk=confidence.hallucination_risk,
            confidence_reason=confidence.reason,
        )

    async def generate_stream(
        self,
        query: str,
        document_id: Optional[str] = None,
        document_ids: Optional[list[str]] = None,
        top_k: int = 10,
    ) -> AsyncIterator[str]:
        """
        Run retrieval, then stream the generation response.
        
        After iteration completes, ``self.last_stream_citations`` and
        ``self.last_stream_retrieval_ms`` are populated so callers can
        send a final citations SSE event.
        
        Yields:
            Text chunks as they arrive from Gemini.
        """
        import time

        # Normalize: single → list
        if document_id and not document_ids:
            document_ids = [document_id]

        # Retrieval (non-streaming — need full context before generation)
        retrieval_start = time.perf_counter()
        chunks = await self.retrieval_pipeline.retrieve(
            query=query, top_k=top_k, document_ids=document_ids
        )
        retrieval_ms = (time.perf_counter() - retrieval_start) * 1000

        # Build citations BEFORE streaming starts so they're available
        citations = self.citation_builder.build_citations(chunks)
        self.last_stream_citations = [c.model_dump() for c in citations]
        self.last_stream_retrieval_ms = round(retrieval_ms, 2)

        # Stream the synthesis
        async for text_chunk in self.synthesizer.synthesize_stream(
            query=query, chunks=chunks
        ):
            yield text_chunk

