"""
Claim-level faithfulness verification (RAGAS-style).

The coarse judge in `rag_eval.py` asks one LLM for a single 0-1 groundedness number —
cheap, but opaque and easy to game. This module does what RAGAS's `faithfulness` metric
does properly:

  1. Decompose the ANSWER into atomic, self-contained factual claims.
  2. Verify each claim against the retrieved CONTEXT (SUPPORTED / UNSUPPORTED).
  3. faithfulness = supported claims / total claims.

That yields an explainable score *and* the exact list of unsupported claims — which is
what actually catches hallucination at 100-PDF scale. Two LLM passes; reuses the existing
`LLMGateway` as the judge. Never raises: returns `score=None` if the judge is unavailable.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from loguru import logger

_EXTRACT_SYS = (
    "Break the ANSWER into a numbered list of atomic, self-contained factual claims — "
    "each a single verifiable statement with no pronouns referring outside it. Ignore "
    "questions, opinions, hedges, and filler. Output ONLY the numbered list (`1. ...`). "
    "If the answer contains no verifiable factual claim, output exactly: NONE"
)

_VERIFY_SYS = (
    "You verify whether each numbered CLAIM is supported by the CONTEXT. Judge ONLY from "
    "the CONTEXT — do not use outside knowledge. A claim is SUPPORTED only if the context "
    "states or directly entails it. Output one line per claim, exactly:\n"
    "<number>: SUPPORTED\n<number>: UNSUPPORTED\nNothing else."
)


@dataclass
class FaithfulnessReport:
    score: Optional[float]                     # supported / total, or None if unavailable
    n_total: int = 0
    n_supported: int = 0
    claims: list[dict] = field(default_factory=list)   # [{claim, supported}]
    unsupported: list[str] = field(default_factory=list)
    note: str = ""

    def to_dict(self) -> dict:
        return {
            "score": self.score,
            "n_total": self.n_total,
            "n_supported": self.n_supported,
            "unsupported": self.unsupported,
            "note": self.note,
        }

    @property
    def hallucination_risk(self) -> str:
        """Map the faithfulness score onto the validator's risk vocabulary."""
        if self.score is None:
            return "unknown"
        if self.n_total == 0:
            return "none"
        if self.score >= 0.95:
            return "none"
        if self.score >= 0.8:
            return "low"
        if self.score >= 0.6:
            return "medium"
        return "high"


def _extract_claims(text: str, max_claims: int) -> list[str]:
    """Parse a numbered list into claim strings (drops the leading number)."""
    if not text or text.strip().upper().startswith("NONE"):
        return []
    claims: list[str] = []
    for line in text.splitlines():
        m = re.match(r"\s*\d+[.)]\s*(.+\S)\s*$", line)
        if m:
            claims.append(m.group(1).strip())
    return claims[:max_claims]


def _parse_verdicts(text: str, n: int) -> list[bool]:
    """Parse '<num>: SUPPORTED/UNSUPPORTED' lines → per-claim booleans (default False)."""
    verdicts = [False] * n
    for line in (text or "").splitlines():
        m = re.match(r"\s*(\d+)\s*[:.)-]\s*(SUPPORTED|UNSUPPORTED|YES|NO|TRUE|FALSE)", line.strip(), re.I)
        if not m:
            continue
        idx = int(m.group(1)) - 1
        if 0 <= idx < n:
            verdicts[idx] = m.group(2).upper() in ("SUPPORTED", "YES", "TRUE")
    return verdicts


async def verify_faithfulness(
    answer: str,
    context: str,
    gateway=None,
    max_claims: int = 12,
) -> FaithfulnessReport:
    """Decompose `answer` into claims and verify each against `context`. Never raises."""
    if not answer or not answer.strip():
        return FaithfulnessReport(score=None, note="empty answer")
    if not context or not context.strip():
        # Nothing to ground against → cannot vouch for any claim.
        return FaithfulnessReport(score=0.0 if answer.strip() else None, note="no context")

    try:
        if gateway is None:
            from app.llm.gateway import LLMGateway
            gateway = LLMGateway.get_instance()

        # 1) Extract atomic claims from the answer.
        extract_out = await gateway.generate(
            prompt=f"ANSWER:\n{answer[:4000]}",
            system_instruction=_EXTRACT_SYS,
            temperature=0.0, max_tokens=600,
        )
        claims = _extract_claims(extract_out, max_claims)
        if not claims:
            return FaithfulnessReport(score=1.0, n_total=0, n_supported=0,
                                      note="no verifiable factual claims")

        # 2) Verify all claims against the context in one pass.
        numbered = "\n".join(f"{i + 1}. {c}" for i, c in enumerate(claims))
        verify_out = await gateway.generate(
            prompt=f"CONTEXT:\n{context[:8000]}\n\nCLAIMS:\n{numbered}",
            system_instruction=_VERIFY_SYS,
            temperature=0.0, max_tokens=400,
        )
        verdicts = _parse_verdicts(verify_out, len(claims))

        detail = [{"claim": c, "supported": v} for c, v in zip(claims, verdicts)]
        n_sup = sum(1 for v in verdicts if v)
        unsupported = [c for c, v in zip(claims, verdicts) if not v]
        return FaithfulnessReport(
            score=round(n_sup / len(claims), 3),
            n_total=len(claims), n_supported=n_sup,
            claims=detail, unsupported=unsupported,
        )
    except Exception as e:
        logger.debug(f"faithfulness verification unavailable: {e}")
        return FaithfulnessReport(score=None, note=f"judge error: {e}")
