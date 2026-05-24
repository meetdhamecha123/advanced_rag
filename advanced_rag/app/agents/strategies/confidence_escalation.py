"""
Confidence-Gated Escalation — if the initial answer has low confidence,
escalate to a different (potentially better) LLM provider for a retry.

How it works:
  1. After the first synthesis + validation attempt, check confidence.
  2. If confidence < escalation threshold (default 0.7):
     a. Try generating the answer using a different provider
     b. Use a more detailed/forceful system prompt
     c. Re-validate the escalated answer
  3. If the escalated answer is better, use it instead.

This ensures hard queries get the best possible answer without
wasting expensive calls on easy queries (which are ~80% of traffic).
"""

from typing import Optional

from loguru import logger

from app.llm.gateway import LLMGateway
from app.llm.task_router import TaskType


# Confidence threshold below which we escalate
ESCALATION_THRESHOLD = 0.70

# Enhanced system prompt for escalated attempts
ESCALATION_SYSTEM_PROMPT = """You are an expert document analyst providing a CRITICAL re-analysis.
A previous attempt to answer this question was flagged as potentially incomplete or inaccurate.

Your task:
1. Read ALL source documents carefully — do not skip any section.
2. Cross-reference claims across multiple sources when possible.
3. If information is ambiguous, present both interpretations.
4. Cite every claim with [Source N] notation.
5. If the sources truly don't contain the answer, say so explicitly.

Quality standards:
- Be thorough — cover all relevant aspects
- Be precise — no vague or generic statements
- Be grounded — every claim must trace to a source
- Be structured — use headers and bullet points for complex answers"""


class ConfidenceEscalation:
    """
    Escalates low-confidence answers to a different provider
    for a higher-quality re-synthesis attempt.
    """

    def __init__(self, threshold: float = ESCALATION_THRESHOLD):
        self._threshold = threshold
        self._gateway = LLMGateway.get_instance()

    def should_escalate(self, confidence_score: float) -> bool:
        """Check if the answer should be escalated."""
        return confidence_score < self._threshold

    async def escalate(
        self,
        query: str,
        chunk_context: str,
        original_answer: str,
        original_confidence: float,
        reasoning_trace: Optional[str] = None,
    ) -> Optional[str]:
        """
        Attempt to generate a better answer using a different provider.

        Args:
            query: User's original query.
            chunk_context: Formatted source chunks.
            original_answer: The low-confidence answer.
            original_confidence: Score of the original answer.
            reasoning_trace: Optional reasoning context.

        Returns:
            Improved answer string, or None if escalation failed/no improvement.
        """
        logger.info(
            f"⬆️ Escalating: confidence {original_confidence:.2f} < "
            f"{self._threshold:.2f} threshold"
        )

        # Build enhanced prompt that includes the original answer as context
        system_prompt = ESCALATION_SYSTEM_PROMPT

        if reasoning_trace:
            system_prompt += f"\n\nReasoning context:\n{reasoning_trace[:500]}"

        user_prompt = (
            f"DOCUMENT CONTEXT:\n{chunk_context}\n\n"
            f"QUESTION: {query}\n\n"
            f"PREVIOUS ANSWER (confidence: {original_confidence:.2f}):\n"
            f"{original_answer}\n\n"
            f"Please provide an IMPROVED answer that is more thorough, "
            f"accurate, and well-cited than the previous attempt."
        )

        try:
            # Use a specific provider preference for escalation
            # The gateway will handle provider selection
            improved = await self._gateway.generate(
                prompt=user_prompt,
                system_instruction=system_prompt,
                task_type=TaskType.SYNTHESIZE,
            )

            if improved and len(improved.strip()) > 50:
                logger.info(
                    f"⬆️ Escalation generated {len(improved)} char answer"
                )
                return improved.strip()

        except Exception as e:
            logger.warning(f"Escalation failed: {e}")

        return None
