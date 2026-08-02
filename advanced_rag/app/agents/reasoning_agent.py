"""
Reasoning Agent — generates a deep reasoning trace before retrieval.

Analyzes query intent, identifies key terms, and optionally produces
sub-queries. This helps the Retrieval Agent search for exactly the
right information.

Replaces: app/reasoning/chain_of_thought.py
"""

from typing import Optional

from loguru import logger

from app.agents.base_agent import BaseAgent, AgentRole
from app.agents.agent_context import AgentContext
from app.llm.prompt_manager import PromptManager


class ReasoningAgent(BaseAgent):
    """
    Generates a reasoning trace for complex queries.
    Helps downstream agents understand WHAT to search for.
    """

    role = AgentRole.REASONING
    name = "Reasoning Agent"
    icon = "🧠"

    def __init__(self):
        super().__init__()
        self._prompt_manager = PromptManager()

    async def execute(self, context: AgentContext) -> None:
        """Generate a reasoning trace and extract key terms."""
        # Skip reasoning for simple factual queries
        if not context.use_reasoning or context.query_type == "factual":
            context.key_terms = context.query.lower().split()[:5]
            logger.debug("Reasoning: skipped (factual/disabled)")
            return

        try:
            doc_id = context.document_ids[0] if context.document_ids else None
            system, prompt = self._prompt_manager.reasoning_prompt(
                context.query, doc_id
            )

            response = await self._llm_call(
                prompt=prompt,
                system_instruction=system,
                task_type="reason",
                context=context,
            )

            self._parse_trace(response, context)
            context.reasoning_trace = response

        except Exception as e:
            logger.warning(f"Reasoning failed, using basic trace: {e}")
            context.key_terms = context.query.lower().split()[:5]

    def _parse_trace(self, response: str, context: AgentContext) -> None:
        """Parse the reasoning response into structured context fields."""
        sub_queries = []

        for line in response.strip().split("\n"):
            line = line.strip()
            if line.startswith("SUB_QUERIES:"):
                rest = line[12:].strip()
                if rest.lower() != "none":
                    sub_queries.append(rest)
            elif line.startswith("KEY_TERMS:"):
                terms = line[10:].strip()
                context.key_terms = [
                    t.strip() for t in terms.split(",") if t.strip()
                ]
            elif line.startswith("SEARCH_STRATEGY:"):
                val = line[16:].strip().lower()
                if val in ("dense", "hybrid", "page_index", "iterative"):
                    context.search_strategy = val
            elif sub_queries and not line.startswith(("SEARCH_", "KEY_", "INTENT:", "QUERY_TYPE:")):
                if line and len(line) > 5:
                    sub_queries.append(line)

        if sub_queries:
            context.sub_queries = sub_queries

    def _get_summary(self, context: AgentContext) -> str:
        parts = []
        if context.key_terms:
            parts.append(f"Key terms: {', '.join(context.key_terms[:5])}")
        if context.sub_queries:
            parts.append(f"{len(context.sub_queries)} sub-queries identified")
        return " | ".join(parts) if parts else "Reasoning trace generated"
