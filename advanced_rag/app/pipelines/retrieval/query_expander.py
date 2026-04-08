"""
Query Expander — generates expanded queries for better retrieval.
Supports HyDE (Hypothetical Document Embeddings) and multi-query expansion.
Uses the LLM to generate alternative phrasings of the user query.
"""

from typing import Optional

from loguru import logger


class QueryExpander:
    """
    Expands a user query into multiple search queries for broader retrieval.
    
    Strategies:
    - Simple: keyword-based expansion (no LLM needed)
    - HyDE: Generate a hypothetical answer, embed that instead (Phase 5 — needs LLM)
    - Multi-query: Generate multiple rephrased queries (Phase 5 — needs LLM)
    """

    async def expand(
        self,
        query: str,
        use_llm: bool = False,
    ) -> list[str]:
        """
        Expand a query into multiple search queries.
        
        Args:
            query: Original user query.
            use_llm: If True, use LLM for expansion (Phase 5).
            
        Returns:
            List of queries (always includes the original).
        """
        queries = [query]

        # Simple keyword reformulation (always available)
        reformulated = self._simple_expand(query)
        if reformulated and reformulated != query:
            queries.append(reformulated)

        # LLM-based expansion will be added in Phase 5
        # if use_llm:
        #     hyde_query = await self._hyde_expand(query)
        #     multi_queries = await self._multi_query_expand(query)
        #     queries.extend(filter(None, [hyde_query, *multi_queries]))

        logger.debug(f"Query expanded: {len(queries)} variants", original=query[:80])
        return queries

    def _simple_expand(self, query: str) -> Optional[str]:
        """
        Simple non-LLM query reformulation.
        Converts questions to keyword-style queries.
        """
        # Strip question words for keyword-focused retrieval
        question_prefixes = [
            "what is ", "what are ", "how to ", "how do ", "how does ",
            "why is ", "why are ", "when did ", "where is ", "who is ",
            "can you ", "could you ", "tell me about ", "explain ",
            "describe ", "what does ", "what was ",
        ]

        lower = query.lower().strip()
        for prefix in question_prefixes:
            if lower.startswith(prefix):
                stripped = query[len(prefix):].strip().rstrip("?")
                if len(stripped) > 10:
                    return stripped

        return None
