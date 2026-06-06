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
        # Classification needs speed, not quality. Groq LPU is fastest (~50-150ms).
        ModelPreference(ProviderType.GROQ, "llama-3.1-8b-instant"),
        ModelPreference(ProviderType.GEMINI, "gemini-2.0-flash"),
    ],
    TaskType.SYNTHESIZE: [
        # Synthesis needs quality + speed. Gemini Flash is the best balance.
        # 1M context handles large chunk windows easily.
        ModelPreference(ProviderType.GEMINI, "gemini-2.0-flash"),
        ModelPreference(ProviderType.OPENROUTER, "google/gemma-4-31b-it:free"),
        ModelPreference(ProviderType.GROQ, "llama-3.1-8b-instant"),
    ],
    TaskType.CODE: [
        # Code/SQL generation needs the strongest model. DeepSeek-V4-Flash
        # excels at code generation, structured output, and complex reasoning.
        ModelPreference(ProviderType.NVIDIA, "deepseek-ai/deepseek-v4-flash"),
        ModelPreference(ProviderType.GEMINI, "gemini-2.0-flash"),
        ModelPreference(ProviderType.GROQ, "llama-3.1-8b-instant"),
    ],
    TaskType.REASON: [
        # Deep reasoning / validation needs raw intelligence. DeepSeek-V4-Flash
        # is optimized for chain-of-thought analysis and reasoning tasks.
        ModelPreference(ProviderType.NVIDIA, "deepseek-ai/deepseek-v4-flash"),
        ModelPreference(ProviderType.GEMINI, "gemini-2.0-flash"),
        ModelPreference(ProviderType.GROQ, "llama-3.1-8b-instant"),
    ],
    TaskType.GENERAL: [
        # No preference — Gateway will use normal round-robin.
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
