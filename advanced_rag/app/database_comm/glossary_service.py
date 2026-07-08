"""
Glossary / semantic-layer auto-generation.

The glossary (business term → authoritative definition/metric/join/synonym) is the
single biggest accuracy lever for text-to-SQL: with it, "revenue", "top customers",
"USA" compile to the SAME correct SQL every time. This module drafts one from a
database's schema via the LLM; a human then edits/approves it (Settings UI).
"""

import json
import re

from loguru import logger

from app.llm.gateway import LLMGateway
from app.llm.task_router import TaskType
from app.database_comm.metadata_store import add_glossary_term

_SYSTEM = (
    "You are a data analyst building a BUSINESS GLOSSARY (semantic layer) for a SQL database. "
    "From the schema, propose the terms an analyst would actually ask about, each mapped to an "
    "AUTHORITATIVE definition a text-to-SQL model can follow literally. Cover:\n"
    "- METRICS with an exact SQL formula — e.g. \"revenue\": \"SUM(order_details.unit_price * order_details.quantity)\"\n"
    "- CANONICAL JOINS for common questions — e.g. \"customer revenue\": \"join customers→orders→order_details, "
    "SUM(unit_price*quantity) grouped by customer\"\n"
    "- SYNONYMS / aliases — e.g. \"clients\": \"the customers table\"\n"
    "- VALUE hints where a column stores a specific format — e.g. \"country\": \"stored as full names like "
    "'United States', not 'USA' — match case-insensitively\"\n"
    "Ground every definition in real table/column names from the schema. Do NOT invent tables. "
    'Return RAW JSON only: {"terms": [{"term": "...", "definition": "..."}, ...]}.'
)


def _json(raw: str) -> dict:
    if not raw:
        return {}
    t = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.MULTILINE).strip()
    try:
        return json.loads(t)
    except Exception:
        m = re.search(r"\{.*\}", t, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                return {}
        return {}


async def auto_generate_glossary(schema_text: str, max_terms: int = 25) -> dict:
    """Draft {term: definition} from a schema. Best-effort — returns {} on failure."""
    if not (schema_text or "").strip():
        return {}
    gateway = LLMGateway.get_instance()
    try:
        raw = await gateway.generate(
            prompt=f"SCHEMA:\n{schema_text[:12000]}\n\nBuild the glossary now.",
            system_instruction=_SYSTEM,
            temperature=0.2, max_tokens=4000, task_type=TaskType.REASON,
        )
    except Exception as e:
        logger.warning(f"Glossary generation failed: {e}")
        return {}
    out: dict = {}
    for item in (_json(raw).get("terms") or []):
        term = str(item.get("term", "")).strip()
        definition = str(item.get("definition", "")).strip()
        if term and definition and len(out) < max_terms:
            out[term] = definition
    return out


async def generate_and_save_glossary(connection_id: str, schema_text: str, max_terms: int = 25) -> dict:
    """Draft AND persist the glossary for a connection. Returns the saved {term: definition}."""
    terms = await auto_generate_glossary(schema_text, max_terms)
    for term, definition in terms.items():
        try:
            await add_glossary_term(connection_id, term, definition)
        except Exception as e:
            logger.warning(f"Failed to save glossary term {term!r}: {e}")
    logger.info(f"Auto-generated {len(terms)} glossary terms for {connection_id}")
    return terms
