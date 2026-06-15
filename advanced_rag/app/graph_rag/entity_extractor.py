"""
LLM-based entity/relation extraction for GraphRAG.

extract_triples()  → (subject, relation, object) triples from a passage.
extract_entities() → key entities mentioned in a query.

Both reuse the existing LLMGateway and parse defensively (LLMs wrap JSON in
fences / add prose); on any failure they return an empty list so graph building
and retrieval degrade gracefully rather than raising.
"""

import json
import re

from loguru import logger

_TRIPLES_SYSTEM = (
    "Extract factual relationships from the text as JSON. Output ONLY a JSON array "
    "of [subject, relation, object] triples (each a short string). Keep entities "
    "canonical and concise. Max 15 triples. No prose, no code fences."
)
_ENTITIES_SYSTEM = (
    "Extract the key named entities/noun phrases from the question as a JSON array "
    "of short strings. Output ONLY the JSON array. No prose, no code fences."
)


def _extract_json_array(text: str):
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.endswith("```"):
            text = text[:-3]
    m = re.search(r"\[.*\]", text, re.DOTALL)
    if not m:
        return []
    try:
        return json.loads(m.group())
    except Exception:
        return []


async def extract_triples(text: str) -> list[tuple[str, str, str]]:
    if not text or not text.strip():
        return []
    try:
        from app.llm.gateway import LLMGateway
        out = await LLMGateway.get_instance().generate(
            prompt=text[:6000], system_instruction=_TRIPLES_SYSTEM,
            temperature=0.0, max_tokens=700,
        )
        raw = _extract_json_array(out)
        triples = []
        for item in raw:
            if isinstance(item, (list, tuple)) and len(item) == 3:
                s, r, o = (str(x).strip() for x in item)
                if s and o:
                    triples.append((s, r, o))
        return triples
    except Exception as e:
        logger.debug(f"Triple extraction skipped: {e}")
        return []


async def extract_entities(query: str) -> list[str]:
    if not query or not query.strip():
        return []
    try:
        from app.llm.gateway import LLMGateway
        out = await LLMGateway.get_instance().generate(
            prompt=query, system_instruction=_ENTITIES_SYSTEM,
            temperature=0.0, max_tokens=200,
        )
        raw = _extract_json_array(out)
        ents = [str(x).strip() for x in raw if str(x).strip()]
        # Fallback: if the LLM gave nothing, use capitalized words as a weak signal.
        if not ents:
            ents = re.findall(r"\b[A-Z][a-zA-Z0-9]+\b", query)
        return ents
    except Exception as e:
        logger.debug(f"Entity extraction skipped: {e}")
        return re.findall(r"\b[A-Z][a-zA-Z0-9]+\b", query)
