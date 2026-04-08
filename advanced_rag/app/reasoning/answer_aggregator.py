"""
Answer Aggregator — merges and deduplicates results from sub-queries.
Produces a unified set of chunks for the final synthesis step.
"""

from loguru import logger

from app.pipelines.retrieval.hybrid_retriever import RetrievedChunk
from app.reasoning.sub_query_handler import SubQueryResult


class AnswerAggregator:
    """
    Merges chunks from multiple sub-queries into a single deduplicated set.
    Keeps the highest-scoring version of each chunk.
    """

    def aggregate(
        self,
        sub_results: list[SubQueryResult],
        max_chunks: int = 15,
    ) -> list[RetrievedChunk]:
        """
        Merge and deduplicate chunks from all sub-query results.
        
        Args:
            sub_results: Results from parallel sub-query execution.
            max_chunks: Maximum chunks to keep after aggregation.
            
        Returns:
            Deduplicated list of chunks sorted by score.
        """
        all_chunks: list[RetrievedChunk] = []

        for result in sub_results:
            if result.success:
                all_chunks.extend(result.chunks)

        if not all_chunks:
            logger.warning("No chunks to aggregate from sub-queries")
            return []

        # Deduplicate by content
        seen: dict[str, RetrievedChunk] = {}
        for chunk in all_chunks:
            key = chunk.content[:200].strip().lower()
            if key not in seen or chunk.score > seen[key].score:
                seen[key] = chunk

        deduped = list(seen.values())
        deduped.sort(key=lambda c: c.score, reverse=True)

        final = deduped[:max_chunks]

        logger.info(
            f"Aggregated: {len(all_chunks)} → {len(deduped)} deduped → {len(final)} final chunks"
        )

        return final
