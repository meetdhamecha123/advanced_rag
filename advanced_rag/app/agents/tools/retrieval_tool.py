"""
Retrieval Tool — wraps the full RetrievalPipeline as a callable tool
for agents. Handles hybrid search, reranking, and page-index retrieval.
"""

from typing import Optional

from loguru import logger

from app.pipelines.retrieval.pipeline import RetrievalPipeline
from app.pipelines.retrieval.hybrid_retriever import RetrievedChunk


class RetrievalTool:
    """
    Tool that agents can call to retrieve relevant document chunks.

    Wraps the existing RetrievalPipeline — agents don't need to
    know the retrieval internals.
    """

    def __init__(self):
        self._pipeline = RetrievalPipeline()

    async def search(
        self,
        query: str,
        top_k: int = 10,
        document_ids: Optional[list[str]] = None,
        use_page_index: bool = True,
        use_reranker: bool = True,
        use_query_expansion: bool = False,
    ) -> list[RetrievedChunk]:
        """
        Search for relevant chunks using hybrid retrieval + reranking.

        Args:
            query: Search query.
            top_k: Maximum chunks to return.
            document_ids: Optional document scope.
            use_query_expansion: Use LLM-based query expansion (HyDE + Multi-Query).

        Returns:
            List of retrieved chunks sorted by relevance.
        """
        try:
            chunks = await self._pipeline.retrieve(
                query=query,
                top_k=top_k,
                document_ids=document_ids,
                use_page_index=use_page_index,
                use_reranker=use_reranker,
                use_query_expansion=use_query_expansion,
            )
            logger.debug(
                f"RetrievalTool: found {len(chunks)} chunks for: {query[:60]}"
            )
            return chunks

        except Exception as e:
            logger.error(f"RetrievalTool failed: {e}")
            return []
