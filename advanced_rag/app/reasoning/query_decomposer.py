"""
Query Decomposer — breaks complex queries into sub-queries.
Uses the LLM to identify multi-part questions and decompose them.
Simple queries pass through unchanged.
"""

from loguru import logger

from app.llm.gemini_client import GeminiClient
from app.llm.prompt_manager import PromptManager


class QueryDecomposer:
    """
    Decomposes complex queries into independent sub-queries.
    Sub-queries are then retrieved and answered in parallel.
    """

    def __init__(self):
        self.llm = GeminiClient()
        self.prompt_manager = PromptManager()

    async def decompose(self, query: str) -> list[str]:
        """
        Break a complex query into sub-queries.
        
        Args:
            query: Original user query.
            
        Returns:
            List of sub-queries. Single-element list if query is simple.
        """
        # Skip decomposition for short/simple queries
        if len(query.split()) < 8 or "?" not in query:
            return [query]

        if not self.llm.is_available:
            logger.debug("LLM unavailable — skipping decomposition")
            return [query]

        try:
            system, prompt = self.prompt_manager.decomposition_prompt(query)
            response = await self.llm.generate(prompt, system_instruction=system)

            # Parse sub-queries (one per line)
            sub_queries = [
                line.strip()
                for line in response.strip().split("\n")
                if line.strip() and len(line.strip()) > 5
            ]

            # Sanity: don't decompose into too many or return empty
            if not sub_queries or len(sub_queries) > 5:
                return [query]

            # If only one sub-query, just use original
            if len(sub_queries) == 1:
                return [query]

            logger.info(
                f"Query decomposed into {len(sub_queries)} sub-queries",
                original=query[:80],
            )
            return sub_queries

        except Exception as e:
            logger.warning(f"Decomposition failed, using original query: {e}")
            return [query]
