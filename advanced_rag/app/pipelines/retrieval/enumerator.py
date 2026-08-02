"""
enumerator.py — exhaustive map-reduce extraction for "list ALL X" questions.

WHY THIS EXISTS
---------------
Similarity retrieval answers "what does the doc say about X" well, but it is
structurally wrong for "list EVERY X". Ranking assumes some chunks matter more;
in an enumeration the 16th item is exactly as relevant as the 1st. Any top_k is a
cutoff, so the model receives a subset and — this is the damaging part — has no
way to know it. It then reports that subset as the complete set:

    "The provided documents contain only these 4 RAG types."

That sentence is a false claim about the user's own document, produced with full
confidence. Raising top_k moves the cliff without removing it: a 100-page PDF is
~600 chunks and no constant makes ranking exhaustive.

THE APPROACH
------------
Cover the document instead of ranking it:

  1. SCROLL   every chunk for the selected documents (paged, ordered, bounded).
  2. MAP      batch the chunks and ask a cheap model to extract matching items
              from each batch — a local question with a small, complete context.
  3. REDUCE   merge batches, dedupe case/punctuation-insensitively, keep first-seen
              order so the result follows document order.

Cost is linear and cheap: ~N/BATCH fast-model calls, no reranking, no expansion.
Coverage is guaranteed by construction rather than hoped for from a threshold.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from loguru import logger

from app.config.settings import get_settings

# Chunks per extraction call. Large enough that a 600-chunk document is ~30 calls,
# small enough that each batch stays well inside the fast model's context and the
# model doesn't start summarising instead of listing.
_BATCH_CHUNKS = 20
# Hard ceiling on chunks swept. At ~512 tokens/chunk this is roughly a 700-page
# document; beyond it we answer from what we swept and say so rather than run for
# minutes. Bounds both latency and spend.
_MAX_CHUNKS = 1200
# Concurrent extraction calls. Bounded so one enumeration can't exhaust the key
# pool and starve other users' requests.
_CONCURRENCY = 4

# Phrases that mean "completeness matters here". Deliberately conservative: a false
# positive costs extra LLM calls, a false negative silently returns a partial list.
_ENUM_PATTERNS = re.compile(
    r"""
    \b(?:list|enumerate|name)\s+(?:me\s+)?(?:all|every|each)\b   |
    \ball\s+(?:of\s+)?(?:the\s+)?(?:types|kinds|sorts|categories|
        methods|approaches|techniques|steps|stages|phases|items|
        options|features|examples|names|sections|chapters)\b      |
    \b(?:every|each)\s+(?:type|kind|method|approach|step|item|section)\b |
    \bhow\s+many\b                                                |
    \bcomplete\s+list\b                                           |
    \bfull\s+list\b                                               |
    \bgive\s+me\s+all\b
    """,
    re.IGNORECASE | re.VERBOSE,
)

_EXTRACT_SYSTEM = (
    "You extract items from a document excerpt for an enumeration question.\n"
    "Return ONLY the items present in THIS excerpt, one per line, no numbering, "
    "no commentary, no markdown.\n"
    "Copy each item's name EXACTLY as written in the excerpt.\n"
    "If the excerpt contains no matching items, reply with the single word NONE.\n"
    "Never invent, infer, or complete a series — only report what is literally present."
)


@dataclass
class EnumerationResult:
    """Outcome of an exhaustive sweep."""
    items: list[str] = field(default_factory=list)
    chunks_scanned: int = 0
    batches: int = 0
    truncated: bool = False          # hit _MAX_CHUNKS — coverage is partial
    ok: bool = True

    @property
    def count(self) -> int:
        return len(self.items)


def is_enumeration_query(query: str) -> bool:
    """True when the question demands completeness rather than relevance."""
    return bool(_ENUM_PATTERNS.search(query or ""))


def _norm_item(s: str) -> str:
    """Loose identity for dedupe: case, punctuation and spacing insensitive."""
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def _clean_line(line: str) -> str:
    """Strip list markers/bold the model may add despite instructions."""
    s = (line or "").strip()
    s = re.sub(r"^\s*(?:[-*•]|\d{1,3}[.)])\s*", "", s)   # bullets / numbering
    s = re.sub(r"^\*\*(.+?)\*\*$", r"\1", s.strip())      # **bold**
    s = s.strip(" |")
    return s.strip()


async def fetch_all_chunks(
    document_ids: Optional[list[str]],
    max_chunks: int = _MAX_CHUNKS,
) -> tuple[list[str], bool]:
    """Scroll EVERY chunk for the given documents, in document order.

    Returns (texts, truncated). Uses scroll rather than search deliberately —
    there is no query to rank by; we want the whole document.
    """
    from qdrant_client import AsyncQdrantClient

    s = get_settings()
    client = AsyncQdrantClient(url=f"http://{s.qdrant_host}:{s.qdrant_port}")
    try:
        from app.pipelines.retrieval.hybrid_retriever import HybridRetriever
        flt = HybridRetriever()._build_document_filter(document_ids)

        collected: list[tuple[int, int, str]] = []
        offset: Any = None
        truncated = False

        while len(collected) < max_chunks:
            points, offset = await client.scroll(
                collection_name=s.qdrant_collection_name,
                scroll_filter=flt,
                limit=min(256, max_chunks - len(collected)),
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            if not points:
                break
            for p in points:
                pl = p.payload or {}
                text = pl.get("text") or pl.get("content") or ""
                if text.strip():
                    collected.append((
                        int(pl.get("page_number") or 0),
                        int(pl.get("chunk_index") or 0),
                        text,
                    ))
            if offset is None:
                break
        else:
            truncated = True

        # Document order, so the extracted list reads in the order it appears.
        collected.sort(key=lambda t: (t[0], t[1]))
        return [t[2] for t in collected], truncated
    finally:
        try:
            await client.close()
        except Exception:
            pass


async def _extract_batch(query: str, texts: list[str], model: Optional[str]) -> list[str]:
    """Ask the fast model which items appear in ONE batch. [] on any failure."""
    from app.llm.gateway import LLMGateway
    from app.llm.task_router import TaskType

    excerpt = "\n\n---\n\n".join(texts)
    prompt = (
        f"Enumeration question: {query.strip()}\n\n"
        f"Document excerpt:\n{excerpt}\n\n"
        "List the matching items found in this excerpt, one per line."
    )
    try:
        kwargs = {"model_override": model} if model else {}
        reply = await LLMGateway.get_instance().generate(
            prompt=prompt,
            system_instruction=_EXTRACT_SYSTEM,
            temperature=0.0,
            max_tokens=1000,
            task_type=TaskType.FAST,
            **kwargs,
        )
    except Exception as e:
        logger.warning(f"enumeration batch failed: {e}")
        return []

    out: list[str] = []
    for raw in (str(reply) or "").splitlines():
        item = _clean_line(raw)
        if not item or item.upper() == "NONE":
            continue
        # Guard against the model narrating instead of listing.
        if len(item) > 120:
            continue
        out.append(item)
    return out


async def enumerate_document(
    query: str,
    document_ids: Optional[list[str]] = None,
    model: Optional[str] = None,
) -> EnumerationResult:
    """Exhaustively extract every item matching `query` across the documents."""
    texts, truncated = await fetch_all_chunks(document_ids)
    if not texts:
        return EnumerationResult(ok=False)

    batches = [texts[i:i + _BATCH_CHUNKS] for i in range(0, len(texts), _BATCH_CHUNKS)]
    sem = asyncio.Semaphore(_CONCURRENCY)

    async def run(b: list[str]) -> list[str]:
        async with sem:
            return await _extract_batch(query, b, model)

    results = await asyncio.gather(*(run(b) for b in batches), return_exceptions=True)

    # Reduce: merge in batch order, dedupe on loose identity, keep first spelling.
    seen: set[str] = set()
    items: list[str] = []
    for r in results:
        if isinstance(r, Exception) or not r:
            continue
        for it in r:
            key = _norm_item(it)
            if not key or key in seen:
                continue
            seen.add(key)
            items.append(it)

    logger.info(
        f"🔢 Enumeration swept {len(texts)} chunks in {len(batches)} batches "
        f"→ {len(items)} unique items{' (TRUNCATED)' if truncated else ''}"
    )
    return EnumerationResult(items=items, chunks_scanned=len(texts),
                             batches=len(batches), truncated=truncated, ok=True)
