"""
RAG evaluation harness (RAGAS-style, dependency-free).

Two kinds of metric:
  - Retrieval (deterministic): context precision/recall computed from the overlap
    between the documents a golden item expects and the documents actually cited.
  - Generation (LLM-judge): faithfulness (is the answer grounded in the retrieved
    context?) and answer relevancy (does it address the question?). These reuse the
    existing LLMGateway as the judge, so no extra service is required.

A golden item is a dict: {"question": str, "expected_doc_ids": [str], ...}.
Run the suite with `python -m scripts.evaluate_rag eval/golden_set.jsonl`.

The deterministic scorers are pure and unit-tested; the LLM-judge scorers are
best-effort and return None if the judge is unavailable, so a CI run without API
keys still produces retrieval metrics.
"""

import json
from dataclasses import dataclass, field
from typing import Optional

from loguru import logger


# ── Deterministic retrieval scorers (pure) ───────────────────────────────────

def context_recall(expected_doc_ids: list[str], retrieved_doc_ids: list[str]) -> float:
    """Fraction of expected documents that were retrieved."""
    expected = set(expected_doc_ids)
    if not expected:
        return 1.0
    hit = expected & set(retrieved_doc_ids)
    return len(hit) / len(expected)


def context_precision(expected_doc_ids: list[str], retrieved_doc_ids: list[str]) -> float:
    """Fraction of retrieved documents that were expected (signal vs noise)."""
    retrieved = set(retrieved_doc_ids)
    if not retrieved:
        return 0.0
    hit = retrieved & set(expected_doc_ids)
    return len(hit) / len(retrieved)


# ── LLM-judge scorers (best-effort, async) ───────────────────────────────────

_JUDGE_FAITHFULNESS = (
    "You are a strict grader. Given CONTEXT and an ANSWER, output ONLY a number "
    "between 0 and 1 for how fully the answer is supported by the context "
    "(1 = every claim is grounded, 0 = unsupported/hallucinated). Output the number only."
)
_JUDGE_RELEVANCY = (
    "You are a strict grader. Given a QUESTION and an ANSWER, output ONLY a number "
    "between 0 and 1 for how directly the answer addresses the question. Number only."
)


def _parse_score(text: str) -> Optional[float]:
    import re
    m = re.search(r"[01](?:\.\d+)?", text or "")
    if not m:
        return None
    return max(0.0, min(1.0, float(m.group())))


async def judge_faithfulness(answer: str, context: str) -> Optional[float]:
    try:
        from app.llm.gateway import LLMGateway
        out = await LLMGateway.get_instance().generate(
            prompt=f"CONTEXT:\n{context[:6000]}\n\nANSWER:\n{answer[:2000]}",
            system_instruction=_JUDGE_FAITHFULNESS, temperature=0.0, max_tokens=8,
        )
        return _parse_score(out)
    except Exception as e:
        logger.debug(f"faithfulness judge unavailable: {e}")
        return None


async def judge_answer_relevancy(answer: str, question: str) -> Optional[float]:
    try:
        from app.llm.gateway import LLMGateway
        out = await LLMGateway.get_instance().generate(
            prompt=f"QUESTION:\n{question}\n\nANSWER:\n{answer[:2000]}",
            system_instruction=_JUDGE_RELEVANCY, temperature=0.0, max_tokens=8,
        )
        return _parse_score(out)
    except Exception as e:
        logger.debug(f"relevancy judge unavailable: {e}")
        return None


# ── Suite runner ─────────────────────────────────────────────────────────────

@dataclass
class EvalResult:
    question: str
    context_precision: float
    context_recall: float
    faithfulness: Optional[float] = None
    answer_relevancy: Optional[float] = None
    retrieved_doc_ids: list[str] = field(default_factory=list)
    # Claim-level faithfulness detail (RAGAS-style) — what makes the score explainable.
    n_claims: int = 0
    n_unsupported: int = 0
    unsupported_claims: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return self.__dict__


def load_golden_set(path: str) -> list[dict]:
    """Load a JSONL golden set (one JSON object per line)."""
    items = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


class RagEvaluator:
    """Runs golden questions through the live RAG pipeline and scores them."""

    def __init__(self, use_llm_judge: bool = True):
        self.use_llm_judge = use_llm_judge

    async def evaluate(self, golden: list[dict]) -> dict:
        from app.services.query_service import QueryService

        qs = QueryService()
        results: list[EvalResult] = []

        for item in golden:
            question = item["question"]
            expected = item.get("expected_doc_ids", [])
            resp = await qs.query(query=question, use_cache=False)

            retrieved_ids = [c.document_id for c in resp.citations] if resp.citations else []
            context = "\n\n".join((c.text_snippet or "") for c in (resp.citations or []))

            r = EvalResult(
                question=question,
                context_precision=round(context_precision(expected, retrieved_ids), 3),
                context_recall=round(context_recall(expected, retrieved_ids), 3),
                retrieved_doc_ids=retrieved_ids,
            )
            if self.use_llm_judge and resp.answer:
                # Claim-level faithfulness (RAGAS-style): explainable + lists unsupported claims.
                from app.eval.faithfulness import verify_faithfulness
                fr = await verify_faithfulness(resp.answer, context)
                # Fall back to the coarse single-number judge only if claim-level was unavailable.
                r.faithfulness = fr.score if fr.score is not None else await judge_faithfulness(resp.answer, context)
                r.n_claims = fr.n_total
                r.n_unsupported = len(fr.unsupported)
                r.unsupported_claims = fr.unsupported
                r.answer_relevancy = await judge_answer_relevancy(resp.answer, question)
            results.append(r)

        return {"results": [r.to_dict() for r in results], "aggregate": self._aggregate(results)}

    @staticmethod
    def _aggregate(results: list[EvalResult]) -> dict:
        def mean(vals):
            vals = [v for v in vals if v is not None]
            return round(sum(vals) / len(vals), 3) if vals else None

        return {
            "n": len(results),
            "context_precision": mean([r.context_precision for r in results]),
            "context_recall": mean([r.context_recall for r in results]),
            "faithfulness": mean([r.faithfulness for r in results]),
            "answer_relevancy": mean([r.answer_relevancy for r in results]),
        }
