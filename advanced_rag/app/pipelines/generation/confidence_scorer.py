"""
Confidence Scorer — estimates answer reliability from retrieval signals.

Produces a 0.0–1.0 confidence score + human-readable explanation by analyzing:
  1. Chunk relevance scores (from reranker / hybrid search)
  2. Coverage: how many chunks meaningfully contribute
  3. Score spread: high variance = uncertain
  4. Answer length vs context length ratio
"""

import statistics
from typing import Optional

from loguru import logger

from app.pipelines.retrieval.hybrid_retriever import RetrievedChunk


class ConfidenceResult:
    """Result of confidence scoring."""

    def __init__(
        self,
        score: float,
        level: str,
        reason: str,
        hallucination_risk: str,
    ):
        self.score = round(min(max(score, 0.0), 1.0), 3)
        self.level = level                  # "high" | "medium" | "low"
        self.hallucination_risk = hallucination_risk  # "low" | "medium" | "high"
        self.reason = reason

    def to_dict(self) -> dict:
        return {
            "score": self.score,
            "level": self.level,
            "hallucination_risk": self.hallucination_risk,
            "reason": self.reason,
        }


class ConfidenceScorer:
    """
    Estimates answer confidence from retrieval quality signals.

    Scoring factors (weighted):
      - Top-chunk score (40%): best chunk's relevance score
      - Coverage (30%): fraction of chunks above relevance threshold
      - Consistency (20%): low variance in scores = consistent evidence
      - Quantity (10%): having enough chunks to draw from
    """

    def __init__(
        self,
        relevance_threshold: float = 0.5,
        high_confidence: float = 0.75,
        low_confidence: float = 0.45,
    ):
        self.relevance_threshold = relevance_threshold
        self.high_confidence = high_confidence
        self.low_confidence = low_confidence

    def score(
        self,
        chunks: list[RetrievedChunk],
        answer: Optional[str] = None,
    ) -> ConfidenceResult:
        """
        Compute confidence score for a RAG answer.

        Args:
            chunks: Retrieved chunks used for generation.
            answer: Optional generated answer (for length analysis).

        Returns:
            ConfidenceResult with score, level, risk, and reason.
        """
        if not chunks:
            return ConfidenceResult(
                score=0.0,
                level="low",
                reason="No relevant chunks retrieved",
                hallucination_risk="high",
            )

        scores = [c.score for c in chunks]

        # ── Factor 1: Top chunk score (40%) ───────────────────────────────
        top_score = max(scores)
        top_factor = min(top_score / 1.0, 1.0)  # Normalize to 0-1

        # ── Factor 2: Coverage — fraction above threshold (30%) ───────────
        relevant_count = sum(1 for s in scores if s >= self.relevance_threshold)
        coverage = relevant_count / len(scores)

        # ── Factor 3: Consistency — inverse of coefficient of variation (20%)
        if len(scores) >= 2:
            mean_score = statistics.mean(scores)
            std_score = statistics.stdev(scores)
            cv = std_score / mean_score if mean_score > 0 else 1.0
            consistency = max(0.0, 1.0 - cv)  # Low CV = high consistency
        else:
            consistency = 0.8  # Single chunk — moderate consistency

        # ── Factor 4: Quantity (10%) ──────────────────────────────────────
        quantity = min(len(chunks) / 5.0, 1.0)  # 5+ chunks = full score

        # ── Weighted combination ──────────────────────────────────────────
        confidence = (
            0.40 * top_factor
            + 0.30 * coverage
            + 0.20 * consistency
            + 0.10 * quantity
        )

        # ── Determine level and risk ──────────────────────────────────────
        if confidence >= self.high_confidence:
            level = "high"
            hallucination_risk = "low"
            reason = self._build_reason_high(relevant_count, len(chunks), top_score)
        elif confidence >= self.low_confidence:
            level = "medium"
            hallucination_risk = "medium"
            reason = self._build_reason_medium(relevant_count, len(chunks), top_score)
        else:
            level = "low"
            hallucination_risk = "high"
            reason = self._build_reason_low(relevant_count, len(chunks), top_score)

        logger.debug(
            f"Confidence: {confidence:.3f} ({level}) — "
            f"top={top_factor:.2f} cov={coverage:.2f} "
            f"cons={consistency:.2f} qty={quantity:.2f}"
        )

        return ConfidenceResult(
            score=confidence,
            level=level,
            reason=reason,
            hallucination_risk=hallucination_risk,
        )

    # ── Reason builders ───────────────────────────────────────────────────

    @staticmethod
    def _build_reason_high(relevant: int, total: int, top: float) -> str:
        return (
            f"High: {relevant}/{total} chunks directly relevant "
            f"(top score: {top:.2f})"
        )

    @staticmethod
    def _build_reason_medium(relevant: int, total: int, top: float) -> str:
        return (
            f"Medium: {relevant}/{total} chunks partially relevant "
            f"(top score: {top:.2f}). Answer may need verification."
        )

    @staticmethod
    def _build_reason_low(relevant: int, total: int, top: float) -> str:
        return (
            f"Low: only {relevant}/{total} chunks marginally relevant "
            f"(top score: {top:.2f}). High risk of hallucination."
        )
