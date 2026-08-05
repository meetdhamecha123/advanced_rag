"""
Adaptive Retrieval Strategy — dynamically tunes retrieval parameters
based on the query type classified by the Router Agent.

Instead of using fixed retrieval settings for every query, this strategy
adjusts:
  - top_k (how many chunks to retrieve)
  - search mode (dense-only, hybrid, page_index priority)
  - score threshold (minimum relevance to keep)
  - query expansion (whether to expand the query)
  - reranking (whether to apply cross-encoder reranking)

Query Type → Strategy Mapping:
  - factual      → Dense search, top_k=5, high threshold, no expansion
  - analytical   → Hybrid search, top_k=15, medium threshold, expansion ON
  - summary      → Page index priority, top_k=20, low threshold, section-based
  - multi_hop    → Iterative retrieval (search → reason → re-search)
  - conversational → Dense search, top_k=5, history-aware rewrite
"""

from dataclasses import dataclass
from typing import Optional

from loguru import logger


@dataclass
class RetrievalConfig:
    """Configuration for a specific retrieval strategy."""
    top_k: int = 10
    use_hybrid: bool = True
    use_page_index: bool = True
    use_reranker: bool = True
    use_query_expansion: bool = True
    score_threshold: float = 0.0          # Minimum score to keep
    dense_weight: float = 0.7             # Dense vs sparse balance
    sparse_weight: float = 0.3
    iterative_rounds: int = 1             # 1 = single pass, 2+ = multi-round
    max_chunks_total: int = 30            # Hard cap on total chunks


# Pre-configured strategies for each query type
STRATEGY_CONFIGS = {
    "factual": RetrievalConfig(
        top_k=5,
        use_hybrid=True,
        use_page_index=False,
        use_reranker=True,
        use_query_expansion=False,
        score_threshold=0.1,          # Lowered: image/OCR docs have lower scores
        dense_weight=0.8,
        sparse_weight=0.2,
        iterative_rounds=1,
        max_chunks_total=10,
    ),
    "analytical": RetrievalConfig(
        top_k=15,
        use_hybrid=True,
        use_page_index=True,          # Sections matter for analysis
        use_reranker=True,
        use_query_expansion=True,     # Expand to catch related terms
        score_threshold=0.15,
        dense_weight=0.6,
        sparse_weight=0.4,           # Keywords matter more
        iterative_rounds=1,
        max_chunks_total=25,
    ),
    "summary": RetrievalConfig(
        top_k=20,
        use_hybrid=True,
        use_page_index=True,          # Page structure matters
        use_reranker=True,
        # Expansion OFF for summaries — the single biggest latency win in this file.
        #
        # LLM query expansion (HyDE + multi-query) exists to find the PASSAGE that
        # answers a specific question. An overview question ("what is in this file?")
        # has no such passage, and decomposition splits it into ~6 sub-queries — each
        # then paying its own expansion LLM call. Measured: 27.1s of a 33s turn, i.e.
        # 92% of the wait before the first token, to gather chunks that do not answer
        # the question anyway.
        #
        # Breadth for these questions now comes from the whole-document summary injected
        # by RetrievalAgent (executive summary + every section). Chunks are still
        # retrieved — hybrid, reranked, top_k=20 — as verbatim support for specifics.
        use_query_expansion=False,
        score_threshold=0.1,          # Keep more chunks for coverage
        dense_weight=0.5,
        sparse_weight=0.5,           # Balance matters for summaries
        iterative_rounds=1,
        max_chunks_total=30,
    ),
    "multi_hop": RetrievalConfig(
        top_k=10,
        use_hybrid=True,
        use_page_index=True,
        use_reranker=True,
        use_query_expansion=True,
        score_threshold=0.15,
        dense_weight=0.7,
        sparse_weight=0.3,
        iterative_rounds=2,          # Search → reason → re-search
        max_chunks_total=20,
    ),
    "conversational": RetrievalConfig(
        top_k=5,
        use_hybrid=True,
        use_page_index=False,
        use_reranker=True,
        use_query_expansion=False,
        score_threshold=0.25,
        dense_weight=0.8,
        sparse_weight=0.2,
        iterative_rounds=1,
        max_chunks_total=10,
    ),
}

# Default config if query type is unknown
DEFAULT_CONFIG = RetrievalConfig()

# When no chunk clears the score threshold, keep this many top-ranked chunks anyway.
# Small enough to stay honest about weak relevance, large enough to answer from.
_MIN_CHUNKS_FLOOR = 5


class AdaptiveRetrieval:
    """
    Selects and applies the optimal retrieval configuration
    based on the Router Agent's query classification.
    """

    def get_config(self, query_type: str) -> RetrievalConfig:
        """
        Get the retrieval configuration for a query type.

        Args:
            query_type: Classification from the Router Agent.

        Returns:
            RetrievalConfig with optimal settings.
        """
        config = STRATEGY_CONFIGS.get(query_type, DEFAULT_CONFIG)
        logger.debug(
            f"Adaptive retrieval: {query_type} → "
            f"top_k={config.top_k}, hybrid={config.use_hybrid}, "
            f"expansion={config.use_query_expansion}, "
            f"rounds={config.iterative_rounds}"
        )
        return config

    def filter_by_threshold(
        self,
        chunks: list,
        threshold: float,
    ) -> list:
        """
        Remove chunks below the score threshold.

        Args:
            chunks: Retrieved chunks with score attributes.
            threshold: Minimum score to keep.

        Returns:
            Filtered list of chunks.
        """
        if threshold <= 0:
            return chunks

        filtered = [
            c for c in chunks
            if getattr(c, "score", 0) >= threshold
        ]

        # FLOOR: a threshold is meant to TRIM a result set, never to empty it.
        # Absolute rerank scores are query-dependent — a cross-encoder can score every
        # chunk of a perfectly relevant document below 0.1 (table-heavy pages score far
        # lower than prose), and dropping all of them turns "here is your answer" into
        # "I couldn't find relevant information" while the document sits right there.
        # When nothing clears the bar, keep the best few and let synthesis judge: a
        # weak-but-real context beats a guaranteed non-answer.
        if not filtered and chunks:
            ranked = sorted(chunks, key=lambda c: getattr(c, "score", 0), reverse=True)
            keep = ranked[:_MIN_CHUNKS_FLOOR]
            logger.info(
                f"Adaptive threshold: nothing cleared {threshold:.2f} "
                f"(best={getattr(keep[0], 'score', 0):.3f}) — keeping top {len(keep)} "
                f"rather than returning an empty context"
            )
            return keep

        dropped = len(chunks) - len(filtered)
        if dropped > 0:
            logger.debug(
                f"Adaptive threshold: dropped {dropped} chunks "
                f"below {threshold:.2f}"
            )

        return filtered
