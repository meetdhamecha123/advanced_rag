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
    # FAST = latency-critical agent-loop decisions. It USED to be pinned to Gemini
    # Flash → Groq for speed, but that bypassed LLM_PROVIDER_PRIORITY and forced
    # non-preferred providers (defeating a single-provider / Bedrock-only setup and
    # burning Gemini quota during the loop). It now round-robins like every other
    # task, so ALL calls honor the configured provider. Re-add a ModelPreference
    # here only if you deliberately want a dedicated fast model for loop decisions.
    return TASK_PREFERENCES.get(task_type, [])


# ── Reasoning effort per task (for reasoning models like gpt-oss) ─────────────
# "Think before answering" is what stops confused SQL and nonsense tool calls,
# but it costs latency + tokens — so spend it where it matters (planning, SQL,
# validation) and stay cheap on trivial routing/classification.
#
# SYNTHESIZE is deliberately NOT high-effort: the answer is generated AFTER the
# controller has already planned and gathered everything, so it needs little
# reasoning. High effort here made gpt-oss burn seconds on a hidden reasoning pass
# BEFORE emitting the first token — the answer then "dumped" all at once and
# streaming felt broken. Medium effort → first token appears fast → live streaming.
_HIGH_EFFORT_TASKS = {TaskType.CODE, TaskType.REASON}
_LOW_EFFORT_TASKS = {TaskType.CLASSIFY, TaskType.FAST}


def effort_for_task(task_type: Optional[TaskType], high_effort: str = "high") -> str:
    """Reasoning effort ('low'|'medium'|'high') for a task. `high_effort` lets a
    single setting dial the top tier down (e.g. to 'medium') without code changes.
    Ignored by non-reasoning models; only reasoning models (gpt-oss) honor it."""
    if task_type in _HIGH_EFFORT_TASKS:
        return high_effort
    if task_type in _LOW_EFFORT_TASKS:
        return "low"
    return "medium"
