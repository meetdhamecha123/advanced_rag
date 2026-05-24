"""
Self-Reflection — the AI critiques and improves its own answer.

How it works:
  1. After the Synthesis Agent generates an answer, Self-Reflection kicks in
  2. The LLM is asked to identify weaknesses in the answer:
     - Missing information that's in the sources
     - Unclear explanations
     - Missing or incorrect citations
     - Logical gaps or unsupported claims
  3. Based on the critique, the answer is rewritten with improvements
  4. This produces a measurably higher-quality final answer

Key differences from Validator:
  - Validator only SCORES the answer (pass/fail)
  - Self-Reflection actually REWRITES the answer to fix issues
  - Self-Reflection runs BEFORE validation
  - If reflection improves the answer, validation is more likely to pass

When activated:
  - For complex queries (analytical, multi-hop, summary)
  - After initial synthesis, before validation
  - Max 1 reflection pass (to avoid infinite loops)
"""

import time
from typing import Optional

from loguru import logger

from app.agents.agent_context import AgentContext
from app.llm.gateway import LLMGateway
from app.llm.task_router import TaskType


CRITIQUE_SYSTEM_PROMPT = """You are a rigorous quality reviewer for document-based Q&A answers.

Given the original question, source documents context, and a draft answer, identify ALL weaknesses:

1. **Missing Information**: Key facts in the sources that aren't mentioned in the answer
2. **Inaccurate Claims**: Statements that don't match the source documents
3. **Missing Citations**: Claims that should cite a source but don't use [Source N]
4. **Wrong Citations**: Citations that reference the wrong source
5. **Unclear Explanations**: Passages that are vague or confusing
6. **Structural Issues**: Poor organization, missing headers, etc.
7. **Incomplete Coverage**: Aspects of the question that aren't addressed

Output a structured critique with specific, actionable improvement suggestions.
If the answer is already excellent, say "NO ISSUES FOUND" and explain why."""


REWRITE_SYSTEM_PROMPT = """You are a document Q&A assistant performing a quality improvement pass.

You will receive:
- The original question
- Source document context
- A draft answer
- A critique identifying weaknesses

Your task: Rewrite the answer to fix ALL identified issues while:
- Keeping everything that was already correct
- Adding missing information from the sources
- Fixing citation errors
- Improving clarity and structure
- Using [Source N] notation for all claims

Output ONLY the improved answer. No meta-commentary."""


class SelfReflection:
    """
    Self-reflection strategy — critiques and improves the AI's own answer.

    Usage:
        reflection = SelfReflection()
        improved = await reflection.reflect_and_improve(context, chunk_context)
    """

    def __init__(self):
        self._gateway = LLMGateway.get_instance()

    async def reflect_and_improve(
        self,
        context: AgentContext,
        chunk_context: str,
    ) -> Optional[str]:
        """
        Critique the current answer and produce an improved version.

        Args:
            context: Agent context with the draft answer.
            chunk_context: Formatted source document chunks.

        Returns:
            Improved answer string, or None if reflection failed.
        """
        if not context.answer or len(context.answer) < 50:
            return None

        start = time.perf_counter()

        logger.info("🪞 Self-reflection: critiquing draft answer...")

        context.add_thinking_step(
            agent="reflection",
            step="Analyzing answer for weaknesses...",
            icon="🪞",
        )

        # Step 1: Generate critique
        critique = await self._generate_critique(
            context.query, chunk_context, context.answer
        )

        if not critique:
            logger.info("Self-reflection: critique generation failed, keeping original")
            return None

        # Check if no issues were found
        if "NO ISSUES FOUND" in critique.upper():
            elapsed_ms = (time.perf_counter() - start) * 1000
            context.add_thinking_step(
                agent="reflection",
                step=f"Answer quality verified — no issues found ({elapsed_ms:.0f}ms)",
                icon="✨",
                elapsed_ms=round(elapsed_ms, 1),
            )
            logger.info("🪞 Self-reflection: answer is already high quality")
            return None  # Keep original

        # Step 2: Rewrite based on critique
        improved = await self._rewrite_with_critique(
            context.query, chunk_context, context.answer, critique
        )

        elapsed_ms = (time.perf_counter() - start) * 1000

        if improved and len(improved) > 50:
            # Summarize what was improved
            improvement_summary = self._summarize_improvements(critique)
            context.add_thinking_step(
                agent="reflection",
                step=f"Improved: {improvement_summary} ({elapsed_ms:.0f}ms)",
                icon="✨",
                elapsed_ms=round(elapsed_ms, 1),
            )
            logger.info(
                f"🪞 Self-reflection complete in {elapsed_ms:.0f}ms — "
                f"answer improved from {len(context.answer)} to {len(improved)} chars"
            )
            return improved

        logger.warning("Self-reflection: rewrite failed or too short, keeping original")
        return None

    async def _generate_critique(
        self,
        question: str,
        chunk_context: str,
        answer: str,
    ) -> Optional[str]:
        """Generate a critique of the draft answer."""
        prompt = (
            f"QUESTION: {question}\n\n"
            f"SOURCE DOCUMENTS:\n{chunk_context[:3000]}\n\n"
            f"DRAFT ANSWER:\n{answer}\n\n"
            f"Please provide a detailed critique of this answer."
        )

        try:
            critique = await self._gateway.generate(
                prompt=prompt,
                system_instruction=CRITIQUE_SYSTEM_PROMPT,
                temperature=0.2,  # Low temp for precise critique
                task_type=TaskType.REASON,
            )
            return critique.strip()
        except Exception as e:
            logger.warning(f"Self-reflection critique failed: {e}")
            return None

    async def _rewrite_with_critique(
        self,
        question: str,
        chunk_context: str,
        original_answer: str,
        critique: str,
    ) -> Optional[str]:
        """Rewrite the answer incorporating the critique feedback."""
        prompt = (
            f"QUESTION: {question}\n\n"
            f"SOURCE DOCUMENTS:\n{chunk_context[:3000]}\n\n"
            f"DRAFT ANSWER:\n{original_answer}\n\n"
            f"CRITIQUE:\n{critique}\n\n"
            f"Please rewrite the answer to address all identified issues."
        )

        try:
            improved = await self._gateway.generate(
                prompt=prompt,
                system_instruction=REWRITE_SYSTEM_PROMPT,
                temperature=0.3,
                task_type=TaskType.SYNTHESIZE,
            )
            return improved.strip()
        except Exception as e:
            logger.warning(f"Self-reflection rewrite failed: {e}")
            return None

    @staticmethod
    def _summarize_improvements(critique: str) -> str:
        """Extract a brief summary of what was improved from the critique."""
        # Count improvement categories mentioned
        categories = []
        if any(w in critique.lower() for w in ["missing", "not mentioned", "omit"]):
            categories.append("added missing info")
        if any(w in critique.lower() for w in ["citation", "source", "[source"]):
            categories.append("fixed citations")
        if any(w in critique.lower() for w in ["unclear", "vague", "confusing"]):
            categories.append("improved clarity")
        if any(w in critique.lower() for w in ["structure", "organization", "format"]):
            categories.append("better structure")
        if any(w in critique.lower() for w in ["inaccurat", "incorrect", "wrong"]):
            categories.append("corrected errors")

        if not categories:
            categories = ["refined quality"]

        return ", ".join(categories[:3])
