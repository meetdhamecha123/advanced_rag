"""
Prompt Manager — centralized template loader and variable injection.
Single point of access for all prompt templates.
"""

from typing import Optional

from app.llm.prompt_templates.synthesis import build_synthesis_prompt
from app.llm.prompt_templates.reasoning import build_reasoning_prompt
from app.llm.prompt_templates.decomposition import build_decomposition_prompt


class PromptManager:
    """Central access point for all prompt template builders."""

    @staticmethod
    def synthesis_prompt(
        query: str,
        chunks: list[dict],
    ) -> tuple[str, str]:
        """Build a grounded answer synthesis prompt."""
        return build_synthesis_prompt(query, chunks)

    @staticmethod
    def reasoning_prompt(
        query: str,
        document_id: Optional[str] = None,
    ) -> tuple[str, str]:
        """Build a reasoning-first analysis prompt."""
        return build_reasoning_prompt(query, document_id)

    @staticmethod
    def decomposition_prompt(query: str) -> tuple[str, str]:
        """Build a query decomposition prompt."""
        return build_decomposition_prompt(query)
