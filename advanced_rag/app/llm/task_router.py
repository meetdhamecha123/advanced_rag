"""
Task Router — maps LLM task types to preferred provider + model combos.

Each task type has a ranked list of (provider, model) preferences.
The Gateway tries them in order, falling back to round-robin if all
preferred options are unavailable.

Task Types:
  - classify   → fast, cheap (routing, query classification)
  - synthesize → quality (answer generation, summarization)
  - code       → code-optimized (SQL generation, structured output)
  - reason     → deep reasoning (multi-hop, validation)
  - general    → default round-robin (no preference)
"""

from enum import Enum
from dataclasses import dataclass
from typing import Optional

from app.llm.providers.base import ProviderType


class TaskType(str, Enum):
    """LLM task categories for model routing."""
    CLASSIFY = "classify"         # Query classification, routing
    SYNTHESIZE = "synthesize"     # Answer generation, summarization
    CODE = "code"                 # SQL, code generation, structured output
    REASON = "reason"             # Deep reasoning, validation, multi-hop
    GENERAL = "general"           # Default — no preference


@dataclass
class ModelPreference:
    """A preferred provider + model combo for a task type."""
    provider: ProviderType
    model: str


# ── Task → Model Preferences ─────────────────────────────────────────────────
# Each task has a ranked list. The Gateway tries them in order.
# If all are unavailable, it falls back to normal round-robin.

TASK_PREFERENCES: dict[TaskType, list[ModelPreference]] = {
    TaskType.CLASSIFY: [
        # Nova Micro — fastest + cheapest for classification tasks
        ModelPreference(ProviderType.BEDROCK, "apac.amazon.nova-micro-v1:0"),
    ],
    TaskType.SYNTHESIZE: [
        # Nova Pro — best quality for answer generation and summarization
        ModelPreference(ProviderType.BEDROCK, "apac.amazon.nova-pro-v1:0"),
    ],
    TaskType.CODE: [
        # Nova Pro — strongest reasoning for SQL and code generation
        ModelPreference(ProviderType.BEDROCK, "apac.amazon.nova-pro-v1:0"),
    ],
    TaskType.REASON: [
        # Nova Pro — best for multi-hop reasoning and validation
        ModelPreference(ProviderType.BEDROCK, "apac.amazon.nova-pro-v1:0"),
    ],
    TaskType.GENERAL: [
        # No explicit preference → Gateway uses round-robin (hits Bedrock Nova Pro)
    ],
}


def resolve_model(
    task_type: Optional[TaskType],
) -> list[ModelPreference]:
    """
    Get the ranked model preferences for a task type.

    Args:
        task_type: The task category. None → GENERAL (round-robin).

    Returns:
        Ranked list of (provider, model) preferences. Empty = round-robin.
    """
    if task_type is None:
        return []
    return TASK_PREFERENCES.get(task_type, [])
