"""
Decomposition Agent — breaks complex queries into simpler sub-queries
that can be answered individually and merged.

Only activated when the Router Agent sets needs_decomposition=True,
or when the query contains multiple distinct questions.

Replaces: app/reasoning/sub_query_handler.py (partial)
"""

from loguru import logger

from app.agents.base_agent import BaseAgent, AgentRole
from app.agents.agent_context import AgentContext


DECOMPOSITION_SYSTEM_PROMPT = """You are a query decomposer for a document Q&A system.
Break the complex query into 2-4 simpler sub-queries that can each be answered independently.

Output ONLY the sub-queries, one per line, prefixed with numbers:
1. [first sub-query]
2. [second sub-query]
3. [third sub-query]

Rules:
- Each sub-query should be self-contained (answerable without the others)
- Keep sub-queries specific and focused
- Maximum 4 sub-queries
- Do NOT include explanations or commentary"""


class DecompositionAgent(BaseAgent):
    """
    Breaks complex queries into answerable sub-queries.
    Only runs when needs_decomposition=True.
    """

    role = AgentRole.DECOMPOSITION
    name = "Decomposition Agent"
    icon = "🧩"

    async def execute(self, context: AgentContext) -> None:
        """Decompose the query into sub-queries."""
        if not context.needs_decomposition:
            logger.debug("Decomposition: skipped (not needed)")
            return

        # If reasoning already found sub-queries, use those
        if context.sub_queries and len(context.sub_queries) >= 2:
            logger.debug(
                f"Decomposition: using {len(context.sub_queries)} "
                f"sub-queries from Reasoning Agent"
            )
            return

        try:
            response = await self._llm_call(
                prompt=f"Complex query to decompose: {context.query}",
                system_instruction=DECOMPOSITION_SYSTEM_PROMPT,
                task_type="classify",
            )

            sub_queries = self._parse_sub_queries(response)

            if sub_queries:
                context.sub_queries = sub_queries
                logger.info(f"Decomposed into {len(sub_queries)} sub-queries")
            else:
                context.needs_decomposition = False

        except Exception as e:
            logger.warning(f"Decomposition failed: {e}")
            context.needs_decomposition = False

    def _parse_sub_queries(self, response: str) -> list[str]:
        """Extract sub-queries from the LLM response."""
        queries = []
        for line in response.strip().split("\n"):
            line = line.strip()
            # Remove numbering: "1. ", "2) ", "- ", etc.
            if line and len(line) > 5:
                for prefix in ("1.", "2.", "3.", "4.", "1)", "2)", "3)", "4)", "-", "•"):
                    if line.startswith(prefix):
                        line = line[len(prefix):].strip()
                        break
                if line:
                    queries.append(line)

        return queries[:4]  # Cap at 4 sub-queries

    def _get_summary(self, context: AgentContext) -> str:
        if context.sub_queries:
            return f"Split into {len(context.sub_queries)} sub-queries"
        return "No decomposition needed"
