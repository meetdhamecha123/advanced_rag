"""
Search Tool — provides direct access to hybrid search (dense + sparse)
without the full retrieval pipeline (no reranking).

Useful for quick exploratory searches by the Reasoning or Router agents.
"""

from typing import Optional

from loguru import logger

from app.vectorstore.qdrant_client import QdrantConnection
from app.pipelines.retrieval.hybrid_retriever import HybridRetriever, RetrievedChunk


class SearchTool:
    """
    Lightweight search tool for quick vector searches.

    Unlike RetrievalTool, this skips reranking and page-index steps.
    Used when agents need fast, approximate results for planning.
    """

    def __init__(self):
        self._retriever = HybridRetriever()

    async def quick_search(
        self,
        query: str,
        top_k: int = 5,
        document_ids: Optional[list[str]] = None,
    ) -> list[RetrievedChunk]:
        """
        Quick hybrid search without reranking.

        Args:
            query: Search query.
            top_k: Maximum chunks to return.
            document_ids: Optional document scope.

        Returns:
            List of chunks (not reranked, just raw hybrid scores).
        """
        try:
            chunks = await self._retriever.retrieve(
                query=query,
                top_k=top_k,
                document_ids=document_ids,
            )
            logger.debug(
                f"SearchTool: {len(chunks)} results for: {query[:60]}"
            )
            return chunks

        except Exception as e:
            logger.error(f"SearchTool failed: {e}")
            return []
