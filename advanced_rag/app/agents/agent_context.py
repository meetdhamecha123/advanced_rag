"""
Agent Context — shared state object passed between agents during
a single query execution.

The context accumulates data as it flows through the agent pipeline:
  Router → Reasoning → Retrieval → Synthesis → Validator

Each agent reads from and writes to the context, enabling agents
to build on each other's work without tight coupling.
"""

import time
from typing import Optional, Any
from dataclasses import dataclass, field

from app.pipelines.retrieval.hybrid_retriever import RetrievedChunk


@dataclass
class ThinkingStep:
    """A single step in the agent thinking process (streamed to UI)."""
    agent: str             # Agent name: "router", "reasoning", etc.
    step: str              # Human-readable description of what happened
    icon: str              # Emoji icon for the UI
    elapsed_ms: float = 0  # Time taken for this step
    provider: str = ""     # LLM provider used (e.g. "gemini", "groq")
    model: str = ""        # Model used (e.g. "gemini-2.0-flash")
    metadata: dict = field(default_factory=dict)  # Extra data


@dataclass
class AgentContext:
    """
    Shared state that flows through the agent pipeline.

    Each agent reads what it needs and writes its results here.
    The orchestrator creates one context per query and passes it
    through all agents sequentially.

    Attributes:
        query: Original user query.
        document_ids: Scope of documents to search.
        top_k: Max chunks to retrieve.
        use_reasoning: Whether to use reasoning-first pipeline.
        use_cache: Whether to check/store semantic cache.

        # Populated by agents as they execute:
        query_type: Classification from Router (factual/analytical/etc).
        search_strategy: Strategy from Router (dense/hybrid/page_index).
        reasoning_trace: Raw reasoning trace from Reasoning Agent.
        sub_queries: Decomposed sub-queries (if any).
        key_terms: Extracted key terms for search.
        retrieved_chunks: Chunks from Retrieval Agent.
        retrieval_time_ms: Time spent on retrieval.
        answer: Final synthesized answer.
        generation_time_ms: Time spent on generation.
        citations: Built citation objects.
        confidence_score: Validator's confidence score.
        confidence_level: HIGH/MEDIUM/LOW.
        hallucination_risk: Validator's hallucination assessment.
        confidence_reason: Why the validator gave this score.
        is_valid: Whether the answer passed validation.
        thinking_steps: Steps for the live thinking UI.
    """

    # ── Input (set by orchestrator) ───────────────────────────────────
    query: str = ""
    document_ids: Optional[list[str]] = None
    top_k: int = 10
    use_reasoning: bool = True
    # Concrete model id forced for this question's GENERATIVE stages (reasoning,
    # synthesis, validation). Resolved once per turn by the orchestration-layer
    # ModelRouter so a single answer never mixes model tiers mid-flight. None =
    # let the gateway's task routing choose per stage, as before.
    model_override: Optional[str] = None
    use_cache: bool = True

    # ── Router Agent output ───────────────────────────────────────────
    query_type: str = "factual"           # factual, analytical, summary, multi-hop
    search_strategy: str = "hybrid"       # dense, hybrid, page_index, iterative
    needs_decomposition: bool = False

    # ── Reasoning Agent output ────────────────────────────────────────
    reasoning_trace: Optional[str] = None
    sub_queries: Optional[list[str]] = None
    key_terms: list[str] = field(default_factory=list)

    # ── Retrieval Agent output ────────────────────────────────────────
    retrieved_chunks: list[RetrievedChunk] = field(default_factory=list)
    retrieval_time_ms: float = 0.0

    # ── Synthesis Agent output ────────────────────────────────────────
    answer: str = ""
    generation_time_ms: float = 0.0

    # ── Citation data ─────────────────────────────────────────────────
    citations: list = field(default_factory=list)  # list[Citation]

    # ── Re-synthesis loop tracking ────────────────────────────────────
    synthesis_attempts: int = 0          # Incremented each time synthesis runs
    max_synthesis_attempts: int = 3      # 1 original + 2 retries

    # ── Validator Agent output ────────────────────────────────────────
    confidence_score: float = 0.0
    confidence_level: str = "UNKNOWN"
    hallucination_risk: str = "unknown"
    confidence_reason: str = ""
    is_valid: bool = True

    # ── Thinking steps (for live UI) ──────────────────────────────────
    thinking_steps: list[ThinkingStep] = field(default_factory=list)

    # ── Timing ────────────────────────────────────────────────────────
    _start_time: float = field(default_factory=time.perf_counter)
    total_time_ms: float = 0.0

    # ── Metadata (extra data any agent can attach) ────────────────────
    metadata: dict[str, Any] = field(default_factory=dict)

    # ── Intent Parser output (Phase 1) ────────────────────────────────
    # Populated by IntentParserAgent before the Router runs.
    # For simple queries: single ParsedTask (backward-compatible).
    # For complex queries: multiple ParsedTasks with dependencies.
    parsed_tasks: list = field(default_factory=list)   # list[ParsedTask]
    is_multi_task: bool = False                        # True if > 1 task extracted

    def add_thinking_step(
        self,
        agent: str,
        step: str,
        icon: str = "🔄",
        elapsed_ms: float = 0,
        provider: str = "",
        model: str = "",
        **extra,
    ) -> ThinkingStep:
        """Add a thinking step (will be streamed to the UI)."""
        thinking = ThinkingStep(
            agent=agent,
            step=step,
            icon=icon,
            elapsed_ms=elapsed_ms,
            provider=provider,
            model=model,
            metadata=extra,
        )
        self.thinking_steps.append(thinking)
        return thinking

    def finalize(self) -> None:
        """Mark the context as complete and calculate total time."""
        self.total_time_ms = (time.perf_counter() - self._start_time) * 1000
