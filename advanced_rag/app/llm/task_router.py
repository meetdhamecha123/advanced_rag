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
    FAST = "fast"                 # Latency-critical (agent loop decisions)


@dataclass
class ModelPreference:
    """A preferred provider + model combo for a task type."""
    provider: ProviderType
    model: str


# ── Task → Model Preferences ─────────────────────────────────────────────────
# Each task has a ranked list. The Gateway tries them in order.
# If all are unavailable, it falls back to normal round-robin.
#
# SINGLE GLOBAL MODEL: all task types are intentionally left empty so every LLM
# call falls through to the gateway's round-robin path, which uses the provider
# from LLM_PROVIDER_PRIORITY and that provider's configured model (for Bedrock,
# BEDROCK_MODEL_ID). This makes ".env" the single source of truth for the model
# used across SQL generation, classification, summarization, and general chat —
# change BEDROCK_MODEL_ID and every operation follows. To pin a specific model
# per task again, add ModelPreference entries below.

TASK_PREFERENCES: dict[TaskType, list[ModelPreference]] = {
    TaskType.CLASSIFY: [],
    TaskType.SYNTHESIZE: [],
    TaskType.CODE: [],
    TaskType.REASON: [],
    TaskType.GENERAL: [],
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
    # FAST = latency-critical agent-loop decisions. These run MANY times per query
    # and must be quick, so we pin them to fast models (Gemini Flash → Groq) rather
    # than letting them fall onto a slow round-robin pick (e.g. Bedrock-235B). The
    # gateway skips any provider with no keys, so this degrades gracefully.
    if task_type == TaskType.FAST:
        from app.config.settings import get_settings
        s = get_settings()
        return [
            ModelPreference(ProviderType.GEMINI, s.gemini_model),
            ModelPreference(ProviderType.GROQ, s.groq_model),
        ]
    return TASK_PREFERENCES.get(task_type, [])
