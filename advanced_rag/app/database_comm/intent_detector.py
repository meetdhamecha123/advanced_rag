"""
Intent Detector — classifies user queries as READ / DML / DDL / ADMIN.

Runs BEFORE SQL generation to determine:
  - Whether the operation needs user confirmation
  - What risk level applies
  - How to present the result in the UI

Two detection paths:
  1. Fast regex heuristic (~0ms) — catches obvious patterns
  2. LLM-assisted (~200ms) — for ambiguous or complex prompts

Falls back to READ if uncertain (safe default).
"""

import re
import json
from enum import Enum
from typing import Optional
from dataclasses import dataclass, field

from loguru import logger

from app.llm.gateway import LLMGateway
from app.llm.task_router import TaskType


# ── Intent Types ──────────────────────────────────────────────────────────────


class QueryIntent(str, Enum):
    """Database query intent classification."""
    READ = "READ"       # SELECT, analytics, reporting
    DML = "DML"         # INSERT, UPDATE, DELETE
    DDL = "DDL"         # CREATE TABLE, ALTER, DROP TABLE
    ADMIN = "ADMIN"     # TRUNCATE, GRANT, REVOKE


# ── Intent Result ─────────────────────────────────────────────────────────────


@dataclass
class IntentResult:
    """Result of intent detection."""
    intent: QueryIntent = QueryIntent.READ
    operation: str = "SELECT"
    target_tables: list[str] = field(default_factory=list)
    risk_level: str = "safe"       # safe, low, medium, high, critical
    summary: str = ""
    estimated_affected_rows: Optional[int] = None
    requires_confirmation: bool = False
    confidence: float = 1.0        # 0.0 to 1.0

    @property
    def is_write(self) -> bool:
        """Check if this intent involves write operations."""
        return self.intent in (QueryIntent.DML, QueryIntent.DDL, QueryIntent.ADMIN)


# ── Regex Patterns for Fast Classification ────────────────────────────────────

# DML patterns — data modification
_DML_PATTERNS = re.compile(
    r"\b(insert|add|create\s+(?:a\s+)?(?:new\s+)?(?:record|row|entry|data)|"
    r"update|modify|change|set\s+\w+\s+to|"
    r"delete|remove|erase|purge)\b",
    re.IGNORECASE,
)

# DDL patterns — schema modification
_DDL_PATTERNS = re.compile(
    r"\b(create\s+table|alter\s+table|drop\s+table|"
    r"add\s+column|remove\s+column|rename\s+(?:table|column)|"
    r"create\s+index|drop\s+index|create\s+view|drop\s+view)\b",
    re.IGNORECASE,
)

# ADMIN patterns — administrative operations
_ADMIN_PATTERNS = re.compile(
    r"\b(truncate|grant|revoke|vacuum|analyze\s+table|"
    r"drop\s+database|flush|reset)\b",
    re.IGNORECASE,
)

# READ patterns — explicit read indicators (helps disambiguate)
_READ_PATTERNS = re.compile(
    r"\b(show|list|display|find|search|count|sum|average|"
    r"get|fetch|retrieve|what\s+(?:is|are)|how\s+many|"
    r"tell\s+me|describe|explain|report|analyze|compare|"
    r"top\s+\d+|most|least|highest|lowest|total)\b",
    re.IGNORECASE,
)

# Operation extraction — determines the specific SQL operation
_OPERATION_MAP = {
    "insert": "INSERT",
    "add": "INSERT",
    "update": "UPDATE",
    "modify": "UPDATE",
    "change": "UPDATE",
    "delete": "DELETE",
    "remove": "DELETE",
    "erase": "DELETE",
    "purge": "DELETE",
    "create table": "CREATE TABLE",
    "alter table": "ALTER TABLE",
    "drop table": "DROP TABLE",
    "truncate": "TRUNCATE",
    "grant": "GRANT",
    "revoke": "REVOKE",
}


# ── LLM Classification Prompt ────────────────────────────────────────────────

_CLASSIFY_SYSTEM = """You are a SQL intent classifier. Analyze the user's natural language query and determine what type of database operation they want.

Return ONLY valid JSON with this exact structure:
{
  "intent": "READ" | "DML" | "DDL" | "ADMIN",
  "operation": "SELECT" | "INSERT" | "UPDATE" | "DELETE" | "CREATE TABLE" | "ALTER TABLE" | "DROP TABLE" | "TRUNCATE" | "GRANT" | "REVOKE",
  "target_tables": ["table_name"],
  "risk_level": "safe" | "low" | "medium" | "high" | "critical",
  "summary": "One-line summary of what the user wants to do",
  "estimated_affected_rows": null or number
}

Rules:
- READ: Any SELECT, analytics, reporting, counting, listing, showing data
- DML: INSERT (adding rows), UPDATE (modifying rows), DELETE (removing rows)
- DDL: CREATE TABLE, ALTER TABLE, DROP TABLE, CREATE INDEX, etc.
- ADMIN: TRUNCATE, GRANT, REVOKE, VACUUM, etc.
- When ambiguous, default to READ
- For DELETE/DROP: risk_level = "high" or "critical"
- For INSERT: risk_level = "low"
- For UPDATE: risk_level = "medium"
- For SELECT: risk_level = "safe"
"""


# ── Intent Detector ───────────────────────────────────────────────────────────


class IntentDetector:
    """
    Detects the intent behind a natural language database query.

    Uses a fast regex path for obvious patterns, falling back to
    LLM classification for ambiguous queries.
    """

    def __init__(self):
        pass

    async def detect(self, question: str) -> IntentResult:
        """
        Detect the intent of a natural language database query.

        Args:
            question: The user's natural language question.

        Returns:
            IntentResult with classified intent and metadata.
        """
        # Step 1: Try fast regex classification
        result = self._regex_classify(question)

        if result.confidence >= 0.8:
            logger.info(
                f"🎯 Intent (regex): {result.intent.value}/{result.operation} "
                f"(confidence={result.confidence:.0%})"
            )
            return result

        # Step 2: Fall back to LLM classification
        try:
            llm_result = await self._llm_classify(question)
            if llm_result:
                logger.info(
                    f"🎯 Intent (LLM): {llm_result.intent.value}/{llm_result.operation} "
                    f"(confidence={llm_result.confidence:.0%})"
                )
                return llm_result
        except Exception as e:
            logger.warning(f"LLM intent classification failed: {e}")

        # Fallback: use regex result even with low confidence
        logger.info(
            f"🎯 Intent (fallback): {result.intent.value}/{result.operation} "
            f"(confidence={result.confidence:.0%})"
        )
        return result

    # ── Fast Regex Path ───────────────────────────────────────────────────

    def _regex_classify(self, question: str) -> IntentResult:
        """
        Fast regex-based intent classification.

        Returns an IntentResult. High confidence for clear patterns,
        low confidence for ambiguous ones (triggers LLM fallback).
        """
        result = IntentResult()
        q_lower = question.lower().strip()

        # Check for ADMIN patterns first (most restrictive)
        if _ADMIN_PATTERNS.search(q_lower):
            result.intent = QueryIntent.ADMIN
            result.risk_level = "critical"
            result.requires_confirmation = True
            result.confidence = 0.9
            result.operation = self._extract_operation(q_lower) or "ADMIN"
            result.summary = f"Administrative operation: {result.operation}"
            return result

        # Check for DDL patterns
        if _DDL_PATTERNS.search(q_lower):
            result.intent = QueryIntent.DDL
            result.risk_level = "high"
            result.requires_confirmation = True
            result.confidence = 0.9
            result.operation = self._extract_operation(q_lower) or "DDL"
            result.summary = f"Schema modification: {result.operation}"
            return result

        # Check for DML patterns
        dml_match = _DML_PATTERNS.search(q_lower)
        if dml_match:
            # But also check if READ patterns are present — might be ambiguous
            has_read_signal = _READ_PATTERNS.search(q_lower)

            if has_read_signal and not self._has_strong_dml_signal(q_lower):
                # Ambiguous — "show me" + "delete" could mean different things
                result.intent = QueryIntent.READ
                result.operation = "SELECT"
                result.risk_level = "safe"
                result.requires_confirmation = False
                result.confidence = 0.5  # Low confidence → trigger LLM
                result.summary = "Ambiguous query — defaulting to read"
                return result

            result.intent = QueryIntent.DML
            result.operation = self._extract_operation(q_lower) or "DML"
            result.requires_confirmation = True
            result.confidence = 0.85

            # Set risk based on operation
            if result.operation == "DELETE":
                result.risk_level = "high"
            elif result.operation == "UPDATE":
                result.risk_level = "medium"
            else:
                result.risk_level = "low"

            result.summary = f"Data modification: {result.operation}"
            return result

        # Default to READ
        result.intent = QueryIntent.READ
        result.operation = "SELECT"
        result.risk_level = "safe"
        result.requires_confirmation = False
        result.confidence = 0.9 if _READ_PATTERNS.search(q_lower) else 0.7
        result.summary = "Data query"
        return result

    def _has_strong_dml_signal(self, q_lower: str) -> bool:
        """Check if the query has a strong DML signal (not just a keyword mention)."""
        strong_patterns = [
            r"\binsert\s+(?:\d+|new|a)\b",           # "insert 3", "insert new"
            r"\badd\s+(?:\d+|new|a)\b",               # "add 3 rows", "add new"
            r"\bdelete\s+(?:all|the|every)\b",         # "delete all", "delete the"
            r"\bremove\s+(?:all|the|every)\b",         # "remove all"
            r"\bupdate\s+(?:the|all|every)\b",         # "update the"
            r"\bchange\s+(?:the|all)\b",               # "change the"
            r"\bset\s+\w+\s+(?:to|=)\b",               # "set name to"
        ]
        return any(re.search(p, q_lower) for p in strong_patterns)

    @staticmethod
    def _extract_operation(q_lower: str) -> Optional[str]:
        """Extract the most likely SQL operation from the query text."""
        for pattern, operation in _OPERATION_MAP.items():
            if re.search(rf"\b{re.escape(pattern)}\b", q_lower):
                return operation
        return None

    # ── LLM Classification Path ───────────────────────────────────────────

    async def _llm_classify(self, question: str) -> Optional[IntentResult]:
        """
        Use the LLM to classify ambiguous queries.

        Uses TaskType.CLASSIFY for fast, cheap inference (typically routed
        to Groq for lowest latency).
        """
        gateway = LLMGateway.get_instance()

        prompt = f"Classify the intent of this database query:\n\n\"{question}\""

        response = await gateway.generate(
            prompt=prompt,
            system_instruction=_CLASSIFY_SYSTEM,
            temperature=0.05,
            max_tokens=300,
            task_type=TaskType.CLASSIFY,
        )

        return self._parse_llm_response(response.strip())

    @staticmethod
    def _parse_llm_response(response: str) -> Optional[IntentResult]:
        """Parse the LLM's JSON response into an IntentResult."""
        try:
            # Clean up response — strip markdown fences if present
            text = response.strip()
            text = re.sub(r'^```(?:json)?\s*', '', text)
            text = re.sub(r'\s*```$', '', text)
            text = text.strip()

            data = json.loads(text)

            intent_str = data.get("intent", "READ").upper()
            intent = QueryIntent(intent_str) if intent_str in QueryIntent.__members__ else QueryIntent.READ

            result = IntentResult(
                intent=intent,
                operation=data.get("operation", "SELECT"),
                target_tables=data.get("target_tables", []),
                risk_level=data.get("risk_level", "safe"),
                summary=data.get("summary", ""),
                estimated_affected_rows=data.get("estimated_affected_rows"),
                requires_confirmation=intent != QueryIntent.READ,
                confidence=0.9,
            )
            return result

        except (json.JSONDecodeError, ValueError, KeyError) as e:
            logger.warning(f"Failed to parse LLM intent response: {e}")
            return None
