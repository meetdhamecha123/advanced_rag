"""
Router Agent — classifies queries using FAST keyword matching.
Zero LLM calls. Instant classification (~0ms).
"""

from loguru import logger

from app.agents.base_agent import BaseAgent, AgentRole
from app.agents.agent_context import AgentContext


# Keyword patterns for classification
_ANALYTICAL_KEYWORDS = {
    "compare", "contrast", "analyze", "evaluate", "assess", "difference",
    "differences", "pros and cons", "advantages", "disadvantages", "trade-off",
    "versus", "vs", "better", "worse", "impact", "effect", "why",
}

_MULTI_HOP_KEYWORDS = {
    "relationship", "connection", "relate", "linked", "cause", "consequence",
    "how does", "what happens when", "chain", "sequence", "lead to",
}

_SUMMARY_KEYWORDS = {
    "summarize", "summary", "overview", "brief", "outline", "main points",
    "key points", "tldr", "gist", "recap", "highlights", "about this document",
    "about this", "information about", "tell me about",
}


class RouterAgent(BaseAgent):
    """
    Classifies queries using keyword matching. Zero LLM calls.
    """

    role = AgentRole.ROUTER
    name = "Router Agent"
    icon = "🔍"

    async def execute(self, context: AgentContext) -> None:
        """Classify the query type using fast keyword matching."""
        query = context.query.lower().strip()
        words = set(query.split())

        # Check keyword overlaps
        if words & _ANALYTICAL_KEYWORDS:
            context.query_type = "analytical"
            context.search_strategy = "hybrid"
        elif words & _MULTI_HOP_KEYWORDS:
            context.query_type = "multi_hop"
            context.search_strategy = "hybrid"
        elif words & _SUMMARY_KEYWORDS:
            context.query_type = "summary"
            context.search_strategy = "hybrid"
        else:
            context.query_type = "factual"
            context.search_strategy = "dense"

        context.needs_decomposition = False

        logger.debug(
            f"Router: {context.query_type}/{context.search_strategy} (keyword match)"
        )

    def _get_summary(self, context: AgentContext) -> str:
        return f"{context.query_type} → {context.search_strategy}"
