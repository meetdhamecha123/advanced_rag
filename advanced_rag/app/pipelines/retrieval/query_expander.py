"""
Query Expander — generates expanded queries for better retrieval.

Strategies:
  1. Simple: keyword-based prefix stripping (no LLM, always active)
  2. HyDE: Hypothetical Document Embeddings — LLM generates a hypothetical
     answer, which is then used as the search query. Dramatically improves
     retrieval for abstract/conceptual queries.
  3. Multi-query: LLM generates multiple rephrased queries for broader recall.
"""

from typing import Optional

from loguru import logger


HYDE_SYSTEM_PROMPT = """You are a helpful assistant. Given a question, write a short, factual paragraph that COULD be the answer to the question. Write it as if you are quoting from a textbook or reference document.

Rules:
- Write 2-4 sentences maximum
- Be factual and specific — do NOT hedge or say "I think"
- Do NOT start with "The answer is..." — just state the facts directly
- Write in the style of a document, not a conversation"""

HYDE_PROMPT_TEMPLATE = """Write a hypothetical paragraph that answers this question:

{query}

Remember: write it as a factual statement, not a conversational response."""

MULTI_QUERY_SYSTEM_PROMPT = """You are a query reformulation engine. Given a user question, generate 2-3 alternative phrasings that would retrieve the same information from a document store.

Rules:
- Each alternative should use different words/phrasing
- Keep the same intent and meaning
- Output ONE query per line, nothing else
- Do NOT number them or add bullets"""

MULTI_QUERY_TEMPLATE = """Generate 2-3 alternative phrasings for this query:

{query}"""


class QueryExpander:
    """
    Expands a user query into multiple search queries for broader retrieval.

    Strategies:
    - Simple: keyword-based expansion (no LLM needed)
    - HyDE: Generate a hypothetical answer, embed that instead
    - Multi-query: Generate multiple rephrased queries
    """

    def __init__(self):
        self._llm = None  # Lazy-loaded to avoid import at module level

    def _get_llm(self):
        """Lazy-load the LLM client."""
        if self._llm is None:
            from app.llm.gemini_client import GeminiClient
            self._llm = GeminiClient()
        return self._llm

    async def expand(
        self,
        query: str,
        use_llm: bool = True,
    ) -> list[str]:
        """
        Expand a query into multiple search queries.
        
        Args:
            query: Original user query.
            use_llm: If True, use LLM for HyDE and multi-query expansion.
            
        Returns:
            List of queries (always includes the original).
        """
        queries = [query]

        # Simple keyword reformulation (always available)
        reformulated = self._simple_expand(query)
        if reformulated and reformulated != query:
            queries.append(reformulated)

        # LLM-based expansion
        if use_llm:
            llm = self._get_llm()
            if llm.is_available:
                # HyDE: hypothetical document for embedding
                hyde_query = await self._hyde_expand(query)
                if hyde_query:
                    queries.append(hyde_query)

                # Multi-query: alternative phrasings
                multi_queries = await self._multi_query_expand(query)
                queries.extend(multi_queries)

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

    async def _hyde_expand(self, query: str) -> Optional[str]:
        """
        HyDE (Hypothetical Document Embeddings):
        Generate a hypothetical answer to the query, then use it as a
        search query. The hypothesis will be semantically closer to the
        actual answer in the vector space than the original question.

        Reference: https://arxiv.org/abs/2212.10496
        """
        try:
            llm = self._get_llm()
            response = await llm.generate(
                prompt=HYDE_PROMPT_TEMPLATE.format(query=query),
                system_instruction=HYDE_SYSTEM_PROMPT,
            )

            # Validate: must be non-empty and not too short
            hypothesis = response.strip()
            if len(hypothesis) < 20:
                logger.debug("HyDE response too short, skipping")
                return None

            # Truncate overly long hypotheses
            if len(hypothesis) > 500:
                hypothesis = hypothesis[:500]

            logger.info(f"HyDE hypothesis generated ({len(hypothesis)} chars)")
            return hypothesis

        except Exception as e:
            logger.warning(f"HyDE expansion failed: {e}")
            return None

    async def _multi_query_expand(self, query: str) -> list[str]:
        """
        Generate multiple alternative phrasings of the query using LLM.
        Returns up to 3 reformulated queries.
        """
        # Skip for very short queries
        if len(query.split()) < 4:
            return []

        try:
            llm = self._get_llm()
            response = await llm.generate(
                prompt=MULTI_QUERY_TEMPLATE.format(query=query),
                system_instruction=MULTI_QUERY_SYSTEM_PROMPT,
            )

            alternatives = [
                line.strip()
                for line in response.strip().split("\n")
                if line.strip() and len(line.strip()) > 10
            ]

            # Sanity: max 3 alternatives, skip if same as original
            alternatives = [
                alt for alt in alternatives[:3]
                if alt.lower().strip("?") != query.lower().strip("?")
            ]

            if alternatives:
                logger.info(f"Multi-query: {len(alternatives)} alternatives generated")

            return alternatives

        except Exception as e:
            logger.warning(f"Multi-query expansion failed: {e}")
            return []
