"""
Validator Agent — checks answer quality, groundedness, and confidence.

Runs AFTER the Synthesis Agent to verify the answer is:
  - Grounded in the source documents (not hallucinated)
  - Complete (answers all parts of the question)
  - Confident (high-quality, specific answer)

If validation fails (confidence < threshold), the orchestrator
can trigger a re-synthesis loop.

Replaces: app/pipelines/generation/confidence_scorer.py
"""

from loguru import logger

from app.agents.base_agent import BaseAgent, AgentRole
from app.agents.agent_context import AgentContext


VALIDATOR_SYSTEM_PROMPT = """You are an answer quality validator for a document Q&A system.
Given a question, source context, and generated answer, assess the quality.

Output EXACTLY these 4 lines (no extra text):

CONFIDENCE: <0.0 to 1.0>
LEVEL: <HIGH|MEDIUM|LOW>
HALLUCINATION_RISK: <none|low|medium|high>
REASON: <one-sentence explanation>

Scoring guide:
- 0.9-1.0 (HIGH): Answer is fully grounded, complete, well-cited
- 0.7-0.89 (MEDIUM): Answer is mostly grounded but may miss some aspects
- 0.5-0.69 (LOW): Answer has gaps or weak grounding
- 0.0-0.49 (LOW): Answer is likely hallucinated or off-topic

Hallucination check:
- none: Every claim is traceable to the sources
- low: Minor inferences but reasonable
- medium: Some claims not clearly supported
- high: Contains information not in sources"""


class ValidatorAgent(BaseAgent):
    """
    Validates answer quality and assigns a confidence score.
    Can trigger re-synthesis if confidence is too low.
    """

    role = AgentRole.VALIDATOR
    name = "Validator Agent"
    icon = "✅"

    # Minimum confidence threshold — below this, orchestrator retries
    CONFIDENCE_THRESHOLD = 0.6

    async def execute(self, context: AgentContext) -> None:
        """Validate the generated answer."""
        if not context.answer or not context.retrieved_chunks:
            context.confidence_score = 0.0
            context.confidence_level = "LOW"
            context.is_valid = False
            return

        # Build validation input
        chunk_text = "\n".join(
            getattr(c, "content", getattr(c, "text", str(c)))[:300]
            for c in context.retrieved_chunks[:5]
        )

        validation_prompt = (
            f"QUESTION: {context.query}\n\n"
            f"SOURCE CONTEXT (abbreviated):\n{chunk_text}\n\n"
            f"GENERATED ANSWER:\n{context.answer}"
        )

        try:
            response = await self._llm_call(
                prompt=validation_prompt,
                system_instruction=VALIDATOR_SYSTEM_PROMPT,
                task_type="reason",
                context=context,
            )
            self._parse_response(response, context)

        except Exception as e:
            logger.warning(f"Validation failed, assuming valid: {e}")
            context.confidence_score = 0.7
            context.confidence_level = "MEDIUM"
            context.hallucination_risk = "unknown"
            context.is_valid = True

        # Opt-in claim-level faithfulness (RAGAS-style): verify each claim against the
        # retrieved context. Grounds hallucination_risk in real evidence and caps confidence
        # so an unfaithful answer can't score "high". Costs one extra LLM pass — hence the flag.
        await self._maybe_verify_faithfulness(context)

        # Determine if answer passes validation
        context.is_valid = context.confidence_score >= self.CONFIDENCE_THRESHOLD

        if not context.is_valid:
            logger.warning(
                f"⚠️ Answer failed validation: "
                f"confidence={context.confidence_score:.2f} "
                f"hallucination={context.hallucination_risk}"
            )

    async def _maybe_verify_faithfulness(self, context: AgentContext) -> None:
        """Run claim-level faithfulness when enabled; fold the result into the scores."""
        from app.config.settings import get_settings
        if not get_settings().rag_faithfulness_verify:
            return
        if not context.answer or not context.retrieved_chunks:
            return
        try:
            from app.eval.faithfulness import verify_faithfulness
            ctx_text = "\n\n".join(
                getattr(c, "content", getattr(c, "text", str(c)))
                for c in context.retrieved_chunks[:12]
            )
            fr = await verify_faithfulness(context.answer, ctx_text, gateway=self._gateway)
            if fr.score is None:
                return
            context.hallucination_risk = fr.hallucination_risk
            # An answer can't be more confident than it is faithful.
            context.confidence_score = min(context.confidence_score, fr.score)
            if fr.unsupported:
                note = f"{len(fr.unsupported)}/{fr.n_total} claims not grounded in sources"
                context.confidence_reason = (
                    f"{context.confidence_reason} | {note}" if context.confidence_reason else note
                )
            logger.info(
                f"🔎 Faithfulness {fr.score:.2f} "
                f"({fr.n_supported}/{fr.n_total} claims grounded) → risk={fr.hallucination_risk}"
            )
        except Exception as e:
            logger.debug(f"faithfulness verify skipped: {e}")

    def _parse_response(self, response: str, context: AgentContext) -> None:
        """Parse the validator LLM response."""
        for line in response.strip().split("\n"):
            line = line.strip()
            if line.startswith("CONFIDENCE:"):
                try:
                    val = float(line.split(":", 1)[1].strip())
                    context.confidence_score = max(0.0, min(1.0, val))
                except (ValueError, IndexError):
                    context.confidence_score = 0.7

            elif line.startswith("LEVEL:"):
                val = line.split(":", 1)[1].strip().upper()
                if val in ("HIGH", "MEDIUM", "LOW"):
                    context.confidence_level = val

            elif line.startswith("HALLUCINATION_RISK:"):
                val = line.split(":", 1)[1].strip().lower()
                if val in ("none", "low", "medium", "high"):
                    context.hallucination_risk = val

            elif line.startswith("REASON:"):
                context.confidence_reason = line.split(":", 1)[1].strip()

    def _get_summary(self, context: AgentContext) -> str:
        status = "✅ Passed" if context.is_valid else "⚠️ Below threshold"
        return (
            f"Confidence {context.confidence_score:.2f} ({context.confidence_level}) — "
            f"Hallucination: {context.hallucination_risk} — {status}"
        )
