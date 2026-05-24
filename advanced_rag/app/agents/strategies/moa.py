"""
Mixture of Agents (MoA) — generates answers from multiple LLM providers
in parallel and uses a judge to pick/merge the best response.

How it works:
  1. Send the same synthesis prompt to 2-3 different LLM providers concurrently
  2. Collect all draft answers
  3. Use a "judge" LLM call to evaluate and select the best answer
     (or merge the strongest parts of each)
  4. Return the winning answer

Benefits:
  - Different models have different strengths (reasoning vs fluency vs precision)
  - The judge picks the answer that best matches the source documents
  - Diversity of perspectives reduces hallucination risk
  - Quality approaches ensemble methods in ML

When activated:
  - Only for complex/analytical queries (not simple factual lookups)
  - Only when multiple providers have available keys
  - Falls back to single-provider synthesis if MoA fails
"""

import asyncio
import time
from typing import Optional

from loguru import logger

from app.agents.agent_context import AgentContext
from app.llm.gateway import LLMGateway
from app.llm.providers.base import ProviderType
from app.llm.task_router import TaskType


JUDGE_SYSTEM_PROMPT = """You are a document Q&A quality judge. You will receive 2-3 draft answers to the same question, all generated from the same source documents.

Your task: Select the BEST answer or synthesize the strongest parts from each.

Evaluation criteria (in priority order):
1. **Groundedness**: Claims must be traceable to the source documents
2. **Completeness**: Covers all aspects of the question
3. **Accuracy**: No factual errors or hallucinations
4. **Citations**: Properly uses [Source N] notation
5. **Clarity**: Well-structured, easy to understand

Output ONLY the final best answer. Do NOT include any meta-commentary like "Draft 2 was best" — just output the answer itself."""


class MixtureOfAgents:
    """
    Generates answers from multiple LLM providers and picks the best one.

    Usage:
        moa = MixtureOfAgents()
        answer = await moa.generate(context, system_prompt, user_prompt)
    """

    def __init__(self, min_providers: int = 2, max_providers: int = 3):
        self._gateway = LLMGateway.get_instance()
        self._min_providers = min_providers
        self._max_providers = max_providers

    async def generate(
        self,
        context: AgentContext,
        system_prompt: str,
        user_prompt: str,
    ) -> Optional[str]:
        """
        Generate answer using Mixture of Agents strategy.

        Returns the best answer, or None if MoA can't be used
        (falls back to single-provider synthesis).
        """
        start = time.perf_counter()

        # Check which providers are available
        available_providers = self._get_available_providers()
        if len(available_providers) < self._min_providers:
            logger.info(
                f"MoA: Only {len(available_providers)} providers available "
                f"(need {self._min_providers}), skipping"
            )
            return None

        providers_to_use = available_providers[:self._max_providers]
        logger.info(
            f"🎭 MoA: Generating {len(providers_to_use)} draft answers "
            f"from {[p.value for p in providers_to_use]}"
        )

        context.add_thinking_step(
            agent="moa",
            step=f"Generating {len(providers_to_use)} parallel drafts...",
            icon="🎭",
        )

        # Generate drafts concurrently
        drafts = await self._generate_drafts(
            providers_to_use, system_prompt, user_prompt
        )

        if len(drafts) < 2:
            logger.warning("MoA: Got fewer than 2 drafts, falling back")
            return drafts[0]["answer"] if drafts else None

        # Judge the drafts
        best_answer = await self._judge_drafts(drafts, context.query, user_prompt)

        elapsed_ms = (time.perf_counter() - start) * 1000
        context.add_thinking_step(
            agent="moa",
            step=f"Selected best from {len(drafts)} drafts ({elapsed_ms:.0f}ms)",
            icon="🏆",
            elapsed_ms=round(elapsed_ms, 1),
        )

        logger.info(
            f"🏆 MoA: Best answer selected from {len(drafts)} drafts "
            f"in {elapsed_ms:.0f}ms"
        )

        return best_answer

    def _get_available_providers(self) -> list[ProviderType]:
        """Get providers that currently have available keys."""
        available = []
        health = self._gateway.get_health_status()

        for ptype in [ProviderType.GEMINI, ProviderType.GROQ, ProviderType.OPENROUTER]:
            pinfo = health.get("providers", {}).get(ptype.value, {})
            avail_keys = pinfo.get("available_keys", 0)

            # Also check circuit breaker
            cb = pinfo.get("circuit_breaker", {})
            cb_state = cb.get("state", "closed")

            if avail_keys > 0 and cb_state != "open":
                available.append(ptype)

        return available

    async def _generate_drafts(
        self,
        providers: list[ProviderType],
        system_prompt: str,
        user_prompt: str,
    ) -> list[dict]:
        """Generate draft answers from multiple providers concurrently."""
        tasks = []
        for provider_type in providers:
            tasks.append(
                self._generate_single_draft(provider_type, system_prompt, user_prompt)
            )

        results = await asyncio.gather(*tasks, return_exceptions=True)

        drafts: list[dict] = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.warning(
                    f"MoA: Draft from {providers[i].value} failed: {result}"
                )
            elif isinstance(result, dict):
                drafts.append(result)

        return drafts

    async def _generate_single_draft(
        self,
        provider_type: ProviderType,
        system_prompt: str,
        user_prompt: str,
    ) -> Optional[dict]:
        """Generate a single draft from a specific provider."""
        try:
            provider = self._gateway._providers[provider_type]
            pool = self._gateway._key_pool._pools.get(provider_type)
            if not pool or not pool.keys:
                return None

            # Find an available key
            key_state = None
            for ks in pool.keys:
                if ks.is_available:
                    key_state = ks
                    break

            if not key_state:
                return None

            start = time.perf_counter()

            response = await provider.generate(
                api_key=key_state.key,
                prompt=user_prompt,
                model=pool.model,
                system_instruction=system_prompt,
                temperature=0.4,  # Slightly creative for diversity
                max_tokens=4096,
            )

            elapsed_ms = (time.perf_counter() - start) * 1000

            return {
                "provider": provider_type.value,
                "model": pool.model,
                "answer": response.content,
                "latency_ms": round(elapsed_ms, 1),
            }

        except Exception as e:
            logger.warning(f"MoA draft from {provider_type.value} failed: {e}")
            return None

    async def _judge_drafts(
        self,
        drafts: list[dict],
        question: str,
        original_prompt: str,
    ) -> str:
        """Use a judge LLM call to pick the best draft answer."""
        # Format the drafts for the judge
        draft_text = ""
        for i, draft in enumerate(drafts, 1):
            draft_text += (
                f"\n--- DRAFT {i} (from {draft['provider']}, "
                f"{draft['latency_ms']:.0f}ms) ---\n"
                f"{draft['answer']}\n"
            )

        judge_prompt = (
            f"QUESTION: {question}\n\n"
            f"CANDIDATE ANSWERS:{draft_text}\n\n"
            f"Select or synthesize the best answer from the candidates above. "
            f"Output ONLY the final answer, no commentary."
        )

        try:
            best = await self._gateway.generate(
                prompt=judge_prompt,
                system_instruction=JUDGE_SYSTEM_PROMPT,
                task_type=TaskType.REASON,
            )
            return best.strip()
        except Exception as e:
            logger.warning(f"MoA judge failed, using first draft: {e}")
            return drafts[0]["answer"]
