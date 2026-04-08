"""
Sub-Query Handler — executes decomposed sub-queries in parallel.
Each sub-query runs through the retrieval pipeline independently.
Results are collected and passed to the answer aggregator.
"""

import asyncio
from typing import Optional
from dataclasses import dataclass, field

from loguru import logger

from app.pipelines.retrieval.hybrid_retriever import RetrievedChunk


@dataclass
class SubQueryResult:
    """Result of a single sub-query execution."""
    sub_query: str
    chunks: list[RetrievedChunk] = field(default_factory=list)
    success: bool = True
    error: Optional[str] = None


class SubQueryHandler:
    """
    Executes sub-queries in parallel with concurrency control.
    Prevents thundering herd from too many concurrent retrieval operations.
    """

    MAX_CONCURRENCY = 5

    async def execute(
        self,
        sub_queries: list[str],
        retrieval_fn,
        document_id: Optional[str] = None,
    ) -> list[SubQueryResult]:
        """
        Execute sub-queries in parallel through the retrieval function.
        
        Args:
            sub_queries: List of decomposed sub-queries.
            retrieval_fn: Async callable(query, document_id) → list[RetrievedChunk]
            document_id: Optional document scope.
            
        Returns:
            List of SubQueryResult for each sub-query.
        """
        semaphore = asyncio.Semaphore(self.MAX_CONCURRENCY)

        async def run_one(sq: str) -> SubQueryResult:
            async with semaphore:
                try:
                    chunks = await retrieval_fn(sq, document_id)
                    return SubQueryResult(sub_query=sq, chunks=chunks)
                except Exception as e:
                    logger.warning(f"Sub-query failed: {sq[:50]} — {e}")
                    return SubQueryResult(
                        sub_query=sq, success=False, error=str(e)
                    )

        results = await asyncio.gather(*[run_one(sq) for sq in sub_queries])

        successful = sum(1 for r in results if r.success)
        logger.info(
            f"Sub-queries executed: {successful}/{len(sub_queries)} succeeded",
        )

        return list(results)
