"""
Retrieval Agent — fetches relevant document chunks using the strategy
selected by the Router Agent.

NOW USES: Adaptive Retrieval Strategy to dynamically tune search parameters
based on query type (factual, analytical, summary, multi-hop, conversational).

Handles:
  - Single-query retrieval (most queries)
  - Multi-query retrieval (when sub-queries exist from Decomposition)
  - Iterative retrieval for multi-hop queries (search → reason → re-search)
  - Strategy-based search parameter tuning (top_k, search type, thresholds)

Tool resolution: Uses ToolRegistry to dynamically resolve the RetrievalTool
instead of a hardcoded import — first step of the Phase 1 tool registry upgrade.
"""

import time
import asyncio
from typing import Optional

from loguru import logger

from app.agents.base_agent import BaseAgent, AgentRole
from app.agents.agent_context import AgentContext
from app.agents.strategies.adaptive_retrieval import AdaptiveRetrieval, RetrievalConfig
from app.pipelines.retrieval.hybrid_retriever import RetrievedChunk
from app.tools.tool_registry import ToolRegistry


class RetrievalAgent(BaseAgent):
    """
    Fetches relevant document chunks based on the Router's strategy.
    Uses Adaptive Retrieval to optimize search parameters per query type.
    Supports parallel retrieval for decomposed sub-queries and
    iterative multi-round retrieval for multi-hop questions.
    """

    role = AgentRole.RETRIEVAL
    name = "Retrieval Agent"
    icon = "📚"

    def __init__(self):
        super().__init__()
        # Resolve the retrieval tool via the ToolRegistry instead of a
        # hardcoded import — makes it easy to swap or extend in the future.
        registry = ToolRegistry()
        self._retrieval_tool = registry.resolve("RETRIEVE_DOCUMENTS", "qdrant")
        self._adaptive = AdaptiveRetrieval()

    async def execute(self, context: AgentContext) -> None:
        """Retrieve chunks using the adaptively selected strategy."""
        start = time.perf_counter()

        # Get adaptive config based on Router's classification
        config = self._adaptive.get_config(context.query_type)

        # Store the config in metadata for observability
        context.metadata["retrieval_config"] = {
            "query_type": context.query_type,
            "top_k": config.top_k,
            "use_hybrid": config.use_hybrid,
            "use_query_expansion": config.use_query_expansion,
            "iterative_rounds": config.iterative_rounds,
            "score_threshold": config.score_threshold,
        }

        if context.sub_queries and len(context.sub_queries) > 1:
            # Parallel retrieval for decomposed sub-queries
            chunks = await self._multi_query_retrieval(
                queries=context.sub_queries,
                config=config,
                document_ids=context.document_ids,
            )
        elif config.iterative_rounds > 1 and context.key_terms:
            # Iterative retrieval for multi-hop queries
            chunks = await self._iterative_retrieval(
                context=context,
                config=config,
            )
        else:
            # Standard single query retrieval
            chunks = await self._retrieval_tool.search(
                query=context.query,
                top_k=config.top_k,
                document_ids=context.document_ids,
                use_page_index=config.use_page_index,
                use_reranker=config.use_reranker,
                use_query_expansion=config.use_query_expansion,
            )

        # Apply score threshold filtering
        chunks = self._adaptive.filter_by_threshold(
            chunks, config.score_threshold
        )

        # Cap total chunks
        if len(chunks) > config.max_chunks_total:
            chunks = chunks[:config.max_chunks_total]

        context.retrieved_chunks = chunks

        # ── Whole-document context (the ChatGPT-parity step) ──────────────────
        # Top-k retrieval answers "find the passage about X" well, but it is the WRONG
        # tool for "what is in this file?" / "summarize this document": the query matches
        # no particular passage, so it returns ~10 arbitrary mid-document chunks and the
        # answer describes those instead of the document. On a 135-page book that reads
        # as three random topics rather than its actual structure.
        #
        # Ingestion already builds a hierarchical summary per document (executive summary
        # + per-section summaries) and stores it in storage/summaries — it was simply
        # never read back. Injecting it gives synthesis whole-document knowledge ALONGSIDE
        # the retrieved passages, which is the context ChatGPT has when it reads the file.
        # Free at query time: it is a disk read, no embedding and no LLM call.
        try:
            from app.agents.strategies.hierarchical_summary import HierarchicalSummarizer

            pages = [
                p for p in (getattr(c, "page_number", None) for c in chunks)
                if isinstance(p, int)
            ]
            doc_summary = HierarchicalSummarizer().get_context_for_query(
                document_ids=context.document_ids or [],
                retrieved_chunk_pages=pages or None,
            )
            if doc_summary:
                context.metadata["document_summary"] = doc_summary
                logger.info(f"📄 Injected document summary ({len(doc_summary)} chars)")
        except Exception as e:
            # Never let an enrichment step break retrieval.
            logger.debug(f"document summary injection skipped: {e}")

        context.retrieval_time_ms = (time.perf_counter() - start) * 1000

        logger.info(
            f"Retrieved {len(chunks)} chunks in "
            f"{context.retrieval_time_ms:.0f}ms "
            f"(strategy: {context.query_type}, top_k: {config.top_k})"
        )

    async def _multi_query_retrieval(
        self,
        queries: list[str],
        config: RetrievalConfig,
        document_ids: Optional[list[str]] = None,
    ) -> list[RetrievedChunk]:
        """
        Retrieve chunks for multiple sub-queries in parallel,
        then deduplicate and merge.
        """
        # Rerank ONCE over the merged pool, not once per sub-query.
        #
        # The cross-encoder is the dominant cost in this path: ~3.4s per call on CPU.
        # Reranking inside every sub-query search meant 5 sub-queries paid it five times
        # (~17s of a 23.6s retrieval) — and the five ranked lists were then merged and
        # re-sorted anyway, so four of those passes were thrown away. Scoring the union
        # once is both cheaper and *better*: the model compares all candidates against
        # each other instead of ranking five isolated shortlists.
        tasks = [
            self._retrieval_tool.search(
                query=q, top_k=config.top_k, document_ids=document_ids,
                use_page_index=config.use_page_index,
                use_reranker=False,
                use_query_expansion=config.use_query_expansion,
            )
            for q in queries
        ]

        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Merge and deduplicate by chunk ID
        seen_ids = set()
        merged = []

        for result in results:
            if isinstance(result, BaseException):
                logger.warning(f"Sub-query retrieval failed: {result}")
                continue
            for chunk in result:
                chunk_id = getattr(chunk, "id", None) or id(chunk)
                if chunk_id not in seen_ids:
                    seen_ids.add(chunk_id)
                    merged.append(chunk)

        # Sort by score descending
        merged.sort(key=lambda c: getattr(c, "score", 0), reverse=True)

        # Cap total chunks (allow more for multi-query)
        max_chunks = config.max_chunks_total
        merged = merged[:max_chunks]

        # Single rerank pass over the union (see note above).
        if config.use_reranker and len(merged) > 1:
            try:
                from app.pipelines.retrieval.reranker import Reranker
                merged = await Reranker().rerank(
                    query=" ".join(queries)[:400],   # the combined information need
                    chunks=merged,
                    top_k=max_chunks,
                )
            except Exception as e:
                logger.warning(f"Merged rerank failed, keeping fused order: {e}")

        return merged

    async def _iterative_retrieval(
        self,
        context: AgentContext,
        config: RetrievalConfig,
    ) -> list[RetrievedChunk]:
        """
        Multi-round iterative retrieval for multi-hop queries.

        Round 1: Search with original query
        Round 2: Search with key terms + reasoning gaps
        Merge and deduplicate across rounds.
        """
        all_chunks = []
        seen_ids = set()

        # Round 1: Original query
        round1 = await self._retrieval_tool.search(
            query=context.query,
            top_k=config.top_k,
            document_ids=context.document_ids,
            use_page_index=config.use_page_index,
            use_reranker=config.use_reranker,
            use_query_expansion=config.use_query_expansion,
        )
        for chunk in round1:
            chunk_id = getattr(chunk, "id", None) or id(chunk)
            if chunk_id not in seen_ids:
                seen_ids.add(chunk_id)
                all_chunks.append(chunk)

        # Round 2: Search with key terms as query refinement
        if context.key_terms and config.iterative_rounds >= 2:
            refined_query = f"{context.query} {' '.join(context.key_terms[:5])}"
            round2 = await self._retrieval_tool.search(
                query=refined_query,
                top_k=config.top_k,
                document_ids=context.document_ids,
                use_page_index=config.use_page_index,
                use_reranker=config.use_reranker,
            )
            for chunk in round2:
                chunk_id = getattr(chunk, "id", None) or id(chunk)
                if chunk_id not in seen_ids:
                    seen_ids.add(chunk_id)
                    all_chunks.append(chunk)

            logger.debug(
                f"Iterative retrieval: round1={len(round1)}, "
                f"round2={len(round2)}, merged={len(all_chunks)}"
            )

        # Sort by score descending
        all_chunks.sort(key=lambda c: getattr(c, "score", 0), reverse=True)

        return all_chunks

    def _get_summary(self, context: AgentContext) -> str:
        count = len(context.retrieved_chunks)
        time_ms = context.retrieval_time_ms
        strategy = context.query_type
        config = context.metadata.get("retrieval_config", {})
        top_k = config.get("top_k", "?")
        rounds = config.get("iterative_rounds", 1)

        parts = [f"Found {count} relevant chunks ({time_ms:.0f}ms)"]
        parts.append(f"strategy={strategy}, top_k={top_k}")

        if context.sub_queries and len(context.sub_queries) > 1:
            parts.append(f"from {len(context.sub_queries)} sub-queries")
        if rounds > 1:
            parts.append(f"{rounds}-round iterative search")

        return " — ".join(parts)
