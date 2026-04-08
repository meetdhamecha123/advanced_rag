"""
Chain of Thought — generates a reasoning trace before retrieval.
The LLM analyzes the query intent, type, and optimal search strategy.
This reasoning informs better retrieval decisions.
"""

from typing import Optional
from dataclasses import dataclass, field

from loguru import logger

from app.llm.gemini_client import GeminiClient
from app.llm.prompt_manager import PromptManager


@dataclass
class ReasoningTrace:
    """Structured output from the reasoning step."""
    intent: str = ""
    query_type: str = "factual"
    sub_queries: list[str] = field(default_factory=list)
    search_strategy: str = "hybrid"
    key_terms: list[str] = field(default_factory=list)
    raw_trace: str = ""


class ChainOfThought:
    """
    Generates a reasoning trace for a query.
    Helps the system understand WHAT to search for before searching.
    """

    def __init__(self):
        self.llm = GeminiClient()
        self.prompt_manager = PromptManager()

    async def reason(
        self,
        query: str,
        document_id: Optional[str] = None,
    ) -> ReasoningTrace:
        """
        Generate a reasoning trace for the query.
        
        Args:
            query: User query.
            document_id: Optional document scope.
            
        Returns:
            ReasoningTrace with parsed intent, type, and strategy.
        """
        if not self.llm.is_available:
            logger.debug("LLM unavailable — returning basic reasoning trace")
            return self._basic_trace(query)

        try:
            system, prompt = self.prompt_manager.reasoning_prompt(query, document_id)
            response = await self.llm.generate(prompt, system_instruction=system)

            trace = self._parse_trace(response)
            trace.raw_trace = response

            logger.info(
                f"Reasoning trace generated",
                intent=trace.intent[:80],
                query_type=trace.query_type,
                strategy=trace.search_strategy,
            )
            return trace

        except Exception as e:
            logger.warning(f"Reasoning failed, using basic trace: {e}")
            return self._basic_trace(query)

    def _parse_trace(self, response: str) -> ReasoningTrace:
        """Parse the LLM reasoning response into structured trace."""
        trace = ReasoningTrace()

        for line in response.strip().split("\n"):
            line = line.strip()
            if line.startswith("INTENT:"):
                trace.intent = line[7:].strip()
            elif line.startswith("QUERY_TYPE:"):
                trace.query_type = line[11:].strip().lower()
            elif line.startswith("SUB_QUERIES:"):
                rest = line[12:].strip()
                if rest.lower() != "none":
                    trace.sub_queries = [rest]
            elif line.startswith("SEARCH_STRATEGY:"):
                trace.search_strategy = line[16:].strip().lower()
            elif line.startswith("KEY_TERMS:"):
                terms = line[10:].strip()
                trace.key_terms = [t.strip() for t in terms.split(",") if t.strip()]
            elif trace.sub_queries and not line.startswith(("SEARCH_", "KEY_")):
                # Continuation of sub-queries
                if line and len(line) > 5:
                    trace.sub_queries.append(line)

        return trace

    def _basic_trace(self, query: str) -> ReasoningTrace:
        """Generate a basic trace without LLM (heuristic-based)."""
        words = query.lower().split()
        return ReasoningTrace(
            intent=query,
            query_type="factual",
            sub_queries=[],
            search_strategy="hybrid",
            key_terms=words[:5],
        )
