"""Answer-satisfaction check — did this answer actually do what was asked?

This is deliberately NOT the faithfulness validator. Faithfulness asks "is every claim
supported by the retrieved sources?", which is a question about honesty. A truncated
answer passes it easily: when a request for every chapter of a book came back with
chapter 11 alone, every word of it was grounded — the answer was faithful and useless.

This asks the other question: **does the answer fulfil the request that was made?**
Different failure mode, different check, and the one that actually bites in practice.

Two stages, cheap first:

  1. **Deterministic checks.** Pattern-level mismatches between request and answer —
     an enumeration request answered with three items, a request for a table answered
     in prose, a "not found" answer produced while sources were retrieved. These cost
     nothing, cannot hallucinate, and catch the common cases outright.
  2. **An LLM judge**, only when stage 1 is clean and the request is complex enough to
     warrant it. Runs on the cheap tier; it is comparing two pieces of text, not
     reasoning about the domain.

The output names the SPECIFIC gaps, because a retry prompt that says "be more
complete" changes nothing. "You listed 4 items; the question asked for all of them and
the sources contain more" changes the answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from loguru import logger


@dataclass
class Satisfaction:
    satisfied: bool = True
    gaps: list[str] = field(default_factory=list)
    checked_by: str = "none"          # deterministic | llm | none
    confidence: float = 1.0

    @property
    def directive(self) -> str:
        """Retry instructions naming what to fix. Empty when nothing is wrong."""
        if self.satisfied or not self.gaps:
            return ""
        bullets = "\n".join(f"- {g}" for g in self.gaps)
        return (
            "YOUR PREVIOUS ANSWER DID NOT FULLY ANSWER THE QUESTION.\n"
            f"{bullets}\n\n"
            "Write the answer again, fixing every point above. Use the FULL context "
            "provided — do not restate the previous answer, and do not claim the "
            "sources lack information that is present in them."
        )


# ── Request-shape detection ──────────────────────────────────────────────────

_WANTS_ALL = re.compile(
    r"\b(?:all|every|each|complete|full|entire|exhaustive)\b|"
    r"\blist\b|\benumerate\b|\bhow many\b",
    re.I,
)
_WANTS_TABLE = re.compile(r"\btable\b|\btabular\b|\bin a table\b|\bcolumns?\b|\bformat.{0,12}table", re.I)
_WANTS_STEPS = re.compile(r"\bstep[- ]by[- ]step\b|\bsteps\b|\bprocedure\b|\bhow (?:do|to)\b", re.I)
_WANTS_COMPARE = re.compile(r"\bcompare\b|\bversus\b|\bvs\.?\b|\bdifference between\b", re.I)
_WANTS_COUNT = re.compile(r"\b(?:top|first|last)\s+(\d{1,3})\b|\b(\d{1,3})\s+(?:examples?|items?|points?|reasons?|ways?)\b", re.I)

# Answers that decline. Matched only in the FIRST part of the answer so a passing
# mention deep in a long, otherwise complete reply doesn't trip it.
_REFUSAL = re.compile(
    r"do(?:es)? not contain|no information|not found in|couldn'?t find|"
    r"unable to (?:find|locate)|not (?:present|available) in the (?:document|provided)|"
    r"try uploading",
    re.I,
)

_TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$", re.M)
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+\S", re.M)


def _count_items(answer: str) -> int:
    """How many discrete items the answer actually delivers (list rows + table rows)."""
    rows = _TABLE_ROW.findall(answer)
    # Discount the header and separator lines of each table block.
    table_items = max(0, len(rows) - 2) if rows else 0
    return len(_LIST_ITEM.findall(answer)) + table_items


def check_deterministic(
    question: str,
    answer: str,
    *,
    chunks_used: int = 0,
    inventory_size: Optional[int] = None,
) -> Satisfaction:
    """Pattern-level request/answer mismatches. No LLM, no network, no false honesty.

    `inventory_size` is the count from an exhaustive enumeration sweep when one ran —
    the only trustworthy ground truth for "how many are there", and far better than
    guessing from ranked chunks.
    """
    q, a = question or "", answer or ""
    gaps: list[str] = []

    head = a[:400]
    if _REFUSAL.search(head) and chunks_used > 0:
        gaps.append(
            f"The answer says the information is missing, but {chunks_used} relevant "
            "source passages were retrieved. Answer from them, or state precisely "
            "which part is genuinely absent."
        )

    delivered = _count_items(a)

    if _WANTS_ALL.search(q):
        if inventory_size and delivered < inventory_size:
            gaps.append(
                f"The question asks for a complete list. A full scan of the document "
                f"found {inventory_size} items, but the answer contains only "
                f"{delivered}. Include every one."
            )
        elif delivered and delivered <= 3:
            gaps.append(
                f"The question asks for a complete list but the answer gives only "
                f"{delivered} item(s). Cover the whole document, not just the "
                "highest-ranked passage."
            )
        elif delivered == 0 and len(a) < 700:
            gaps.append(
                "The question asks for a list or a count, but the answer contains no "
                "enumerated items."
            )

    m = _WANTS_COUNT.search(q)
    if m:
        asked = int(next(g for g in m.groups() if g))
        if 0 < delivered < asked:
            gaps.append(f"The question asks for {asked} items; the answer gives {delivered}.")

    if _WANTS_TABLE.search(q) and not _TABLE_ROW.search(a):
        gaps.append("The question asks for a table; the answer contains no table.")

    if _WANTS_STEPS.search(q) and delivered < 2 and len(a) < 500:
        gaps.append("The question asks for steps; the answer is not broken into steps.")

    return Satisfaction(
        satisfied=not gaps,
        gaps=gaps,
        checked_by="deterministic" if gaps else "none",
        confidence=1.0 if gaps else 0.0,
    )


_JUDGE_SYSTEM = (
    "You check whether an ANSWER does what a QUESTION asked. You are not checking "
    "whether the answer is true — only whether it is COMPLETE and ON-TARGET for the "
    "request.\n"
    "Reply in exactly this form:\n"
    "VERDICT: SATISFIED\n"
    "or\n"
    "VERDICT: INCOMPLETE\n"
    "GAP: <one specific, actionable sentence>\n"
    "GAP: <another, if any>\n\n"
    "Rules:\n"
    "- Judge ONLY against the question. Extra detail is fine; missing parts are not.\n"
    "- A multi-part question needs every part addressed.\n"
    "- If the answer declines while claiming the sources lack the information, that is "
    "INCOMPLETE only if the question was clearly answerable.\n"
    "- Be strict about coverage, lenient about style. Say SATISFIED when in doubt."
)


async def check_with_llm(question: str, answer: str, timeout_s: float = 12.0) -> Satisfaction:
    """LLM judge for requests the patterns can't score. Fails OPEN.

    A verification step that blocks answers when it errors is worse than no
    verification: the user loses a good answer to an unrelated outage.
    """
    try:
        import asyncio
        from app.llm.gateway import LLMGateway
        from app.llm.task_router import TaskType

        prompt = (
            f"QUESTION:\n{question.strip()[:1500]}\n\n"
            f"ANSWER:\n{(answer or '').strip()[:6000]}"
        )
        gateway = LLMGateway.get_instance()
        raw = await asyncio.wait_for(
            gateway.generate(
                prompt=prompt,
                system_instruction=_JUDGE_SYSTEM,
                task_type=TaskType.CLASSIFY,
            ),
            timeout=timeout_s,
        )
        text = (raw or "") if isinstance(raw, str) else str(raw)
        if re.search(r"VERDICT:\s*SATISFIED", text, re.I):
            return Satisfaction(satisfied=True, checked_by="llm", confidence=0.7)
        gaps = [g.strip() for g in re.findall(r"GAP:\s*(.+)", text) if g.strip()][:3]
        if not gaps:
            return Satisfaction(satisfied=True, checked_by="llm", confidence=0.4)
        return Satisfaction(satisfied=False, gaps=gaps, checked_by="llm", confidence=0.7)
    except Exception as e:
        logger.debug(f"satisfaction judge unavailable: {e}")
        return Satisfaction(satisfied=True, checked_by="none", confidence=0.0)


def _worth_llm_check(question: str, answer: str) -> bool:
    """Is this worth an LLM call?

    Skipped for short factual questions with a substantial answer — the common case,
    where the judge nearly always returns SATISFIED and only adds latency and spend.
    """
    q = (question or "").strip()
    if len(q) < 25:
        return False
    multi_part = bool(re.search(r"\band\b|\balso\b|;|\?\s*\w", q, re.I)) or q.count("?") > 1
    return multi_part or len(q) > 90 or len(answer or "") < 220


async def check_answer(
    question: str,
    answer: str,
    *,
    chunks_used: int = 0,
    inventory_size: Optional[int] = None,
    allow_llm: bool = True,
) -> Satisfaction:
    """Full check: deterministic first, LLM only if that came back clean."""
    if not (answer or "").strip():
        return Satisfaction(
            satisfied=False,
            gaps=["The answer is empty."],
            checked_by="deterministic",
        )

    det = check_deterministic(
        question, answer, chunks_used=chunks_used, inventory_size=inventory_size
    )
    if not det.satisfied:
        return det
    if allow_llm and _worth_llm_check(question, answer):
        return await check_with_llm(question, answer)
    return Satisfaction(satisfied=True, checked_by="none", confidence=0.0)


__all__ = ["Satisfaction", "check_answer", "check_deterministic", "check_with_llm"]
