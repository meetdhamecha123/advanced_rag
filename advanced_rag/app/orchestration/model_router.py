"""
model_router.py — decides WHICH Claude tier answers a given question.

The orchestration layer owns this decision so it lives in one place instead of being
buried in the agent loop. One tiny Haiku call classifies the request; the label maps
to a tier, and the router returns the *reason* alongside it so the UI can show WHY a
question ran on a given model instead of Auto being a black box.

Design notes:
  • MANUAL WINS. If the user picked Opus/Sonnet/Haiku, the classifier never runs.
  • Deep research is always the top tier — no classification needed.
  • The classifier is bounded (short timeout, 8 output tokens) and ALWAYS falls back
    to the keyword heuristic, so a slow/failed/rate-limited classify degrades to the
    old behaviour rather than blocking or erroring the question.
  • One model per question: the tier chosen here is forced for every LLM call in that
    question's loop, so the answer never silently changes brains mid-flight.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Callable, Optional

from loguru import logger

from app.config.settings import get_settings

# Tier labels the classifier may return, in ascending capability order.
SIMPLE, MODERATE, COMPLEX = "SIMPLE", "MODERATE", "COMPLEX"

_CLASSIFIER_SYSTEM = (
    "You route a user's request to the cheapest model that can FULLY handle it.\n"
    "Reply with EXACTLY one word — SIMPLE, MODERATE, or COMPLEX — and nothing else.\n\n"
    "SIMPLE = greeting, chit-chat, a direct fact/definition, or a single straightforward "
    "lookup ('list the customers', 'what is the total revenue').\n"
    "MODERATE = a few steps, one data source or one tool, light summarising, a routine "
    "multi-part action ('find the report and email it').\n"
    "COMPLEX = real reasoning or judgement, analysis/comparison across sources, "
    "debugging, writing or reviewing non-trivial code, planning a multi-tool workflow, "
    "or anything where a wrong answer is costly.\n\n"
    "Judge DIFFICULTY, not length: a short question can be COMPLEX ('why did revenue "
    "drop?'), and a long one can be SIMPLE. When genuinely torn, choose the higher tier."
)


@dataclass
class RoutingDecision:
    """What the router decided, and why (the 'why' is shown in the timeline)."""
    model: str          # concrete model id to force for this question
    tier: str           # 'haiku' | 'sonnet' | 'opus'
    label: str          # SIMPLE | MODERATE | COMPLEX | DEEP | MANUAL
    reason: str         # short human-readable justification
    classified: bool    # True → an LLM call made this decision (vs heuristic/manual)


_TIER_LABEL = {"haiku": "Haiku · fast",
               "sonnet": "Sonnet · balanced", "opus": "Opus · deep"}


def tier_display(tier: str) -> str:
    return _TIER_LABEL.get(tier, tier)


def _model_for(tier: str) -> str:
    """Concrete model id for a tier."""
    s = get_settings()
    return {
        "haiku": s.anthropic_model_fast,
        "sonnet": s.anthropic_model_mid,
        "opus": s.anthropic_model,
    }.get(tier, s.anthropic_model_mid)


class ModelRouter:
    """Chooses the model tier for a question (Option B: LLM classifier)."""

    def __init__(self, classify_timeout: float = 6.0):
        self._timeout = classify_timeout

    # ── public API ───────────────────────────────────────────────────────────
    async def route(
        self,
        prompt: str,
        deep: bool,
        mode: str,
        heuristic_simple: Optional[Callable[[str, bool], bool]] = None,
        heuristic_complex: Optional[Callable[[str, bool], bool]] = None,
    ) -> RoutingDecision:
        """Return the routing decision for THIS question.

        `heuristic_*` are the loop's existing keyword checks, injected so the fallback
        path stays identical to the previous behaviour when the classifier is
        unavailable.
        """
        s = get_settings()
        mode = (mode or "auto").strip().lower()

        # 1. Manual selection always wins — never spend a call second-guessing the user.
        if mode in ("haiku", "sonnet", "opus"):
            return RoutingDecision(model=_model_for(mode), tier=mode, label="MANUAL",
                                   reason="you selected this model", classified=False)

        # 2. Deep research is definitionally top-tier.
        if deep:
            return RoutingDecision(model=s.anthropic_model, tier="opus", label="DEEP",
                                   reason="deep research", classified=False)

        # 3. Classify, then map to a tier. Haiku is the cheapest rung — it only takes
        #    the genuinely trivial asks, so a wrong call there is cheap. Everything
        #    with real substance goes to Sonnet or Opus.
        label = await self._classify(prompt)
        if label:
            tier = {SIMPLE: "haiku", MODERATE: "sonnet", COMPLEX: "opus"}[label]
            reason = {SIMPLE: "simple lookup", MODERATE: "multi-step task",
                      COMPLEX: "needs reasoning"}[label]
            return RoutingDecision(model=_model_for(tier), tier=tier, label=label,
                                   reason=reason, classified=True)

        # 4. Classifier unavailable → previous keyword behaviour, unchanged.
        if heuristic_simple and heuristic_simple(prompt, deep):
            return RoutingDecision(model=_model_for("haiku"), tier="haiku",
                                   label=SIMPLE, reason="short, direct ask (heuristic)",
                                   classified=False)
        if heuristic_complex and heuristic_complex(prompt, deep):
            return RoutingDecision(model=s.anthropic_model, tier="opus",
                                   label=COMPLEX, reason="multi-step signals (heuristic)",
                                   classified=False)
        return RoutingDecision(model=s.anthropic_model_mid, tier="sonnet",
                               label=MODERATE, reason="balanced default (heuristic)",
                               classified=False)

    # ── internals ────────────────────────────────────────────────────────────
    async def _classify(self, prompt: str) -> Optional[str]:
        """One bounded call → SIMPLE | MODERATE | COMPLEX, or None on any failure.

        Runs on the gateway's fast tier — this fires on EVERY auto question, so the
        cheapest capable model wins. Any failure returns None and the caller degrades
        to the keyword heuristics rather than blocking the question.
        """
        text = (prompt or "").strip()
        if not text:
            return None
        return await self._classify_once(text, None)

    async def _classify_once(self, text: str, model: Optional[str]) -> Optional[str]:
        try:
            from app.llm.gateway import LLMGateway
            from app.llm.task_router import TaskType

            kwargs = {"model_override": model} if model else {}
            reply = await asyncio.wait_for(
                LLMGateway.get_instance().generate(
                    prompt=f"Request: {text[:2000]}",
                    system_instruction=_CLASSIFIER_SYSTEM,
                    temperature=0.0,
                    max_tokens=16,
                    task_type=TaskType.FAST,
                    **kwargs,
                ),
                timeout=self._timeout,
            )
            out = (str(reply) or "").strip().upper()
            # Order matters: check COMPLEX before SIMPLE so a reply that contains both
            # words (rare, but possible on a chatty model) resolves to the safer tier.
            for label in (COMPLEX, MODERATE, SIMPLE):
                if label in out:
                    return label
            logger.debug(f"model router: unrecognized classify reply {out!r} ({model or 'default'})")
        except asyncio.TimeoutError:
            logger.debug(f"model router: classify timed out ({model or 'default'})")
        except Exception as e:
            logger.debug(f"model router: classify failed on {model or 'default'} ({e})")
        return None


_router: Optional[ModelRouter] = None


def get_model_router() -> ModelRouter:
    global _router
    if _router is None:
        _router = ModelRouter()
    return _router
