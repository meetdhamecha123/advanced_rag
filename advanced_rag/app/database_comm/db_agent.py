"""
DB Agent — Intent-aware NL-to-SQL agent with confirmation workflows.

Flow:
  1. DetectIntent → classify as READ / DML / DDL / ADMIN
  2. AnalyzeSchema → identify relevant tables from user's question
  3. GenerateSQL → use LLM to convert natural language → SQL
  4. ValidateSQL → sanitize + safety analysis
  5. (DML/DDL) PAUSE → yield confirmation_required SSE event
  6. ExecuteSQL → run via DuckDB federation
  7. FormatResults → summarize results in natural language

Supports streaming via SSE (yields thinking steps + answer tokens).

New SSE event types:
  intent              → detected intent metadata
  confirmation_required → pauses for user approval (DML/DDL)
  safety_analysis     → impact analysis for confirmation UI
  clarification_needed → agent gives up, asks user
"""

import asyncio
import time
import re
import uuid
from typing import AsyncIterator, Optional
from dataclasses import dataclass, field
from loguru import logger

from app.config.settings import get_settings
from app.llm.gateway import LLMGateway
from app.llm.task_router import TaskType
from app.database_comm.connection_manager import ConnectionManager
from app.database_comm.security import QuerySanitizer, SafetyAnalysis, RiskLevel, classify_sql
from app.database_comm.intent_detector import IntentDetector, IntentResult, QueryIntent


# ── Pending Confirmation Store ────────────────────────────────────────────────
# In-memory dict with TTL for pending confirmations.
# Key: confirmation_id, Value: PendingConfirmation

@dataclass
class PendingConfirmation:
    """A SQL statement awaiting user confirmation."""
    confirmation_id: str
    sql: str
    intent: IntentResult
    safety: SafetyAnalysis
    state: "DBAgentState"
    created_at: float = field(default_factory=time.time)
    ttl_seconds: float = 300.0  # 5 minutes

    @property
    def is_expired(self) -> bool:
        return (time.time() - self.created_at) > self.ttl_seconds


# Global pending confirmations store
_pending_confirmations: dict[str, PendingConfirmation] = {}


def get_pending(confirmation_id: str) -> Optional[PendingConfirmation]:
    """Get a pending confirmation, cleaning up expired ones."""
    # Clean expired
    expired = [k for k, v in _pending_confirmations.items() if v.is_expired]
    for k in expired:
        del _pending_confirmations[k]

    return _pending_confirmations.get(confirmation_id)


def remove_pending(confirmation_id: str) -> None:
    """Remove a pending confirmation."""
    _pending_confirmations.pop(confirmation_id, None)


# ── Confirmation Helpers ──────────────────────────────────────────────────────

def _confirmation_required(intent, safety) -> bool:
    """Decide whether a write needs user confirmation, per DB_AGENT_AUTONOMY.

    - full             → never confirm (execute everything)
    - confirm_all      → always confirm any write
    - destructive_only → confirm only destructive ops or HIGH/CRITICAL risk
    """
    from app.config.settings import get_settings
    mode = (getattr(get_settings(), "db_agent_autonomy", "destructive_only") or "destructive_only").lower()
    if mode == "full":
        return False
    if mode == "confirm_all":
        return True
    # destructive_only (default)
    if intent and intent.operation in ("DELETE", "DROP TABLE", "DROP DATABASE", "TRUNCATE"):
        return True
    if safety and getattr(safety, "risk_level", None) in (RiskLevel.HIGH, RiskLevel.CRITICAL):
        return True
    if safety and not getattr(safety, "is_safe", True):
        return True
    return False


def _needs_typed_confirmation(intent, safety) -> bool:
    """High-impact operations require the user to type the keyword to confirm."""
    if intent and intent.operation in ("DELETE", "DROP TABLE", "TRUNCATE"):
        return True
    if safety and safety.risk_level in (RiskLevel.HIGH, RiskLevel.CRITICAL):
        return True
    return False


def _safety_payload(safety) -> dict:
    """Serialize a SafetyAnalysis for the safety_analysis SSE event."""
    if not safety:
        return {}
    rl = safety.risk_level
    return {
        "operation": safety.operation,
        "target_tables": safety.target_tables,
        "risk_level": rl.value if hasattr(rl, "value") else str(rl),
        "estimated_affected_rows": safety.estimated_affected_rows,
        "warnings": safety.warnings,
        "is_safe": safety.is_safe,
    }


def _create_pending(state: "DBAgentState") -> str:
    """Register a pending confirmation for the current write and return its id."""
    confirmation_id = str(uuid.uuid4())
    state.confirmation_id = confirmation_id
    state.requires_confirmation = True
    _pending_confirmations[confirmation_id] = PendingConfirmation(
        confirmation_id=confirmation_id,
        sql=state.generated_sql,
        intent=state.intent,
        safety=state.safety_analysis,
        state=state,
    )
    return confirmation_id


# ── State ────────────────────────────────────────────────────────────────────

@dataclass
class DBAgentState:
    """Mutable state flowing through the DB agent pipeline."""
    question: str
    connection_ids: list[str]
    # The ORIGINAL user prompt (agent side). The agent's generated sub-question rarely
    # contains "chart"/"dashboard", so chart-intent detection ORs this in — otherwise a
    # top-level "give me charts too" gets suppressed to a plain table.
    user_intent: Optional[str] = None
    schemas: list[dict] = field(default_factory=list)
    relevant_tables: list[str] = field(default_factory=list)
    generated_sql: str = ""
    sql_valid: bool = False
    validation_error: str = ""
    results: Optional[dict] = None
    answer: str = ""
    trust_report: Optional[dict] = None   # verify-before-answer verdict (read path)
    thinking_steps: list[dict] = field(default_factory=list)
    error: Optional[str] = None
    retry_count: int = 0
    max_retries: int = 2
    empty_retries: int = 0          # times we re-tried a query that returned 0 rows
    max_empty_retries: int = 1      # a 0-row result is usually a value/format mismatch
    execution_time_ms: float = 0.0
    # New intent-aware fields
    intent: Optional[IntentResult] = None
    safety_analysis: Optional[SafetyAnalysis] = None
    requires_confirmation: bool = False
    confirmation_id: Optional[str] = None
    # God-mode fields
    session_id: Optional[str] = None              # conversation memory key
    is_federated: bool = False                     # cross-DB execution active
    federation_specs: list = field(default_factory=list)
    step_results: list = field(default_factory=list)  # multi-step read history
    steps_taken: int = 0

    def add_step(self, agent: str, step: str, icon: str = "🔄"):
        self.thinking_steps.append({
            "agent": agent, "step": step, "icon": icon,
            "timestamp": time.time(),
        })


# ── Schema Prompt Builder ─────────    ───────────────────────────────────────────

def _build_schema_text(schemas: list[dict]) -> str:
    """Format schema info into a compact text representation for the LLM.

    Table references follow the connector type:
    - SQLite (via DuckDB ATTACH): alias.table_name  e.g. user_sqlite.albums
    - CSV/Parquet (loaded directly): just table_name  e.g. data
    """
    parts = []
    for s in schemas:
        raw_alias = s.get("duckdb_alias")           # None = unknown, "" = no prefix, "x" = use x.table
        connector = s.get("connector_type", "unknown")

        # Determine the qualified table reference pattern
        if raw_alias is None:
            # Fallback: try to derive from database_name or connector_type
            raw_alias = s.get("database_name") or s.get("connector_type") or "db"
            alias = raw_alias.replace(" ", "_").replace("-", "_")
            no_prefix = False
        elif raw_alias == "":
            # CSV / direct-load: tables have no schema prefix
            alias = ""
            no_prefix = True
        else:
            alias = raw_alias.replace(" ", "_").replace("-", "_")
            no_prefix = False

        header = f"-- Database (type: {connector})"
        if alias:
            header += f"  alias: '{alias}'"
        parts.append(header)

        for table in s.get("tables", []):
            cols = []
            for c in table.get("columns", []):
                pk = " [PK]" if c.get("is_primary_key") else ""
                fk = f" -> {c['foreign_key']}" if c.get("foreign_key") else ""
                nn = " NOT NULL" if c.get("nullable") is False else ""
                default = f" DEFAULT {c['default_value']}" if c.get("default_value") else ""
                # Real example values teach the model value formats / enums / join keys.
                ex_vals = c.get("sample_values") or []
                ex = f"   e.g. {', '.join(str(v) for v in ex_vals)}" if ex_vals else ""
                cols.append(f"  {c['name']} {c['data_type']}{pk}{nn}{default}{fk}{ex}")
            row_count = f"  -- {table.get('row_count', '?')} rows" if table.get('row_count') is not None else ""
            qualified = table['name'] if no_prefix else f"{alias}.{table['name']}"
            col_block = "\n".join(cols)
            parts.append(f"TABLE {qualified}{row_count}\n{col_block}")
    return "\n\n".join(parts)


# ── F1: RAG Schema Linking (large-schema accuracy) ────────────────────────────
# On big databases, dumping every table into the prompt blows the token budget
# and tanks accuracy (and makes the LLM slow / prone to invalid SQL). For schemas
# above a threshold we index the tables and send only the top-K most relevant to
# the question, expanded by one foreign-key hop so joins still resolve.

# Cache linkers per connection-set + table signature so we don't re-embed every
# request. The key includes table names, so it auto-invalidates on schema change.
_linker_cache: dict = {}


def _linker_cache_key(state: "DBAgentState") -> str:
    parts = []
    for s in state.schemas:
        cid = s.get("connection_id")
        names = ",".join(sorted(t["name"] for t in s.get("tables", [])))
        parts.append(f"{cid}:{names}")
    return "|".join(parts)


def _rag_schema_text(state: "DBAgentState", question: str, total: int) -> Optional[str]:
    """Build (or reuse) a SchemaLinker, retrieve the top-K relevant tables, expand
    by one FK hop, and render ONLY those tables via the existing `_build_schema_text`
    (so alias qualification is preserved). Returns None to signal a full-schema
    fallback. Runs synchronously — call it via asyncio.to_thread (chroma embedding
    is blocking)."""
    from app.database_comm.schema_linker import SchemaLinker

    # Flatten the union of all selected schemas into (unique_key, table) pairs.
    # The key encodes the schema index so same-named tables across federated DBs
    # don't collide.
    items: list[tuple[str, dict]] = []
    key_to_table: dict[str, tuple[int, dict]] = {}
    name_to_key: dict[tuple[int, str], str] = {}
    for si, s in enumerate(state.schemas):
        for t in s.get("tables", []):
            key = f"{si}::{t['name']}"
            items.append((key, t))
            key_to_table[key] = (si, t)
            name_to_key[(si, t["name"])] = key

    cache_key = _linker_cache_key(state)
    linker = _linker_cache.get(cache_key)
    if linker is None:
        linker = SchemaLinker(f"schema_{uuid.uuid4().hex[:8]}")
        linker.build(items)
        _linker_cache[cache_key] = linker

    top_k = max(1, getattr(get_settings(), "db_schema_rag_top_k", 5))
    selected = set(linker.retrieve(question, top_k))

    # Expand by one FK hop (within the same schema) so referenced tables are
    # available for joins. foreign_key is a "ref_table.ref_col" string.
    for key in list(selected):
        si, t = key_to_table[key]
        for c in t.get("columns", []):
            fk = c.get("foreign_key")
            if fk:
                ref_table = str(fk).split(".")[0]
                ref_key = name_to_key.get((si, ref_table))
                if ref_key:
                    selected.add(ref_key)

    # Rebuild filtered schema dicts (only selected tables) and render them.
    filtered = []
    for si, s in enumerate(state.schemas):
        sel = [t for t in s.get("tables", []) if f"{si}::{t['name']}" in selected]
        if sel:
            fs = dict(s)
            fs["tables"] = sel
            filtered.append(fs)
    if not filtered:
        return None  # never send an empty schema — fall back to full

    n_sel = sum(len(fs["tables"]) for fs in filtered)
    header = (f"-- RAG schema linking: showing {n_sel} of {total} tables "
              f"most relevant to this question.\n")
    state.add_step(
        "schema_analyzer",
        f"Large schema ({total} tables) — selected {n_sel} relevant tables via RAG linking",
        "🔎",
    )
    return header + _build_schema_text(filtered)


async def _schema_text_for_question(state: "DBAgentState", question: str) -> str:
    """Schema text for the NL2SQL prompt. Small schemas get the full schema (unchanged
    behavior); large schemas get only the question-relevant tables. Never raises —
    always falls back to the full schema."""
    total = sum(len(s.get("tables", [])) for s in state.schemas)
    threshold = max(1, getattr(get_settings(), "db_schema_rag_threshold", 15))
    if total <= threshold:
        return _build_schema_text(state.schemas)
    try:
        text = await asyncio.to_thread(_rag_schema_text, state, question, total)
        return text or _build_schema_text(state.schemas)
    except Exception as e:
        logger.warning(f"Schema linking failed, using full schema: {e}")
        return _build_schema_text(state.schemas)


# ── Metadata Question Short-Circuit ───────────────────────────────────────────
# Questions like "how many tables" or "list the tables" are about the schema
# itself, which the agent already loaded in analyze_schema(). Answer them
# directly instead of asking the LLM to write a SQL query — that avoids the
# ugly "SELECT 'a' UNION ALL SELECT 'b' ..." enumerations and is instant.

# How many tables are there — many phrasings: "count the tables", "table count",
# "how many tables", "number of tables", "give me the count of table", etc.
_COUNT_TABLES_RE = re.compile(
    r"\b(how many|number of|count)\b.*\btables?\b"
    r"|\btables?\b.*\bcount\b",
    re.I,
)
_LIST_TABLES_RE = re.compile(
    r"(list|show|display|what|which|give me|tell me|name)\b.*\btables\b"
    r"|\btables\b.*\bname",
    re.I,
)
# "row counts" across the whole DB. The loaded schema already carries per-table
# row_count, so these are answerable directly — and generating SQL for them
# produces a giant UNION ALL across every table that overflows the LLM token
# budget and gets truncated into invalid SQL ("syntax error at end of input").
_ROW_COUNT_RE = re.compile(
    r"\brow\s*counts?\b|\bcount\s+(?:of\s+)?rows\b|\bnumber\s+of\s+rows\b|\bhow\s+many\s+rows\b",
    re.I,
)
# "Which table has the MOST / FEWEST records?" — a ranking of tables by size.
# Answered from the loaded per-table row counts (the LLM otherwise emits a giant
# per-table UNION that overflows the token budget). _EXTREME_MIN_RE picks the
# direction (smallest vs largest).
_EXTREME_RE = re.compile(
    r"\b(most|max(?:imum)?|highest|largest|biggest|greatest|top|"
    r"least|min(?:imum)?|lowest|smallest|fewest|bottom)\b",
    re.I,
)
_EXTREME_MIN_RE = re.compile(
    r"\b(least|min(?:imum)?|lowest|smallest|fewest|bottom)\b", re.I,
)


def _metadata_kind(question: str) -> Optional[str]:
    """Return 'count_tables' / 'list_tables' if the question is a table-metadata
    question we can answer directly from the loaded schema, else None.

    Answering these from the schema (instead of generating information_schema SQL)
    makes them deterministic — the LLM otherwise guesses table_schema/table_catalog
    differently per phrasing and returns inconsistent counts (e.g. 35 vs 0)."""
    ql = question.lower()

    # Detailed schema requests (columns/structure) should go through normal SQL.
    if any(w in ql for w in ("column", "describe", "structure", "data type", "datatype")):
        return None

    mentions_tables = bool(re.search(r"\btables?\b", ql))
    about_rows = bool(re.search(r"\b(rows?|records?)\b", ql))

    # "Which table has the most/fewest records?" / "largest table?" — rank tables
    # by their loaded row counts. Checked first so the superlative isn't lost to
    # the row-count / list branches below.
    if mentions_tables and _EXTREME_RE.search(ql) and (
        about_rows or re.search(r"\b(large|larg(?:est|er)|big(?:gest|ger)?|small(?:est|er)?|size)\b", ql)
    ):
        return "least_records" if _EXTREME_MIN_RE.search(ql) else "most_records"

    # Row-counts spanning all/each table → answer from the loaded schema
    # (list_tables already renders "<table> (<n> rows)"). Scoped so a single
    # table count like "how many rows in customers" still goes through SQL.
    if _ROW_COUNT_RE.search(ql) and (
        "tables" in ql or "each" in ql or "every" in ql
        or "per table" in ql or ("all" in ql and "table" in ql)
    ):
        return "list_tables"

    # Table-level metadata only when the question is about tables, not rows/records
    # ("count the customers" or "how many rows in X" must still hit real SQL).
    if mentions_tables and not about_rows:
        if _COUNT_TABLES_RE.search(ql):
            return "count_tables"
        if _LIST_TABLES_RE.search(ql):
            return "list_tables"
    return None


def _collect_tables(state: DBAgentState) -> list[tuple[str, Optional[int]]]:
    out: list[tuple[str, Optional[int]]] = []
    for s in state.schemas:
        for t in s.get("tables", []):
            out.append((t["name"], t.get("row_count")))
    return out


def _primary_db_name(state: DBAgentState) -> Optional[str]:
    for s in state.schemas:
        if s.get("connector_type") in ("mysql", "mariadb", "postgresql") and s.get("database_name"):
            return s["database_name"]
    return None


def _answer_metadata_question(state: DBAgentState) -> bool:
    """If the question is a table-metadata question, populate state.answer /
    state.results directly and return True. Otherwise return False."""
    kind = _metadata_kind(state.question)
    if not kind:
        return False

    tables = _collect_tables(state)
    n = len(tables)
    db = _primary_db_name(state)
    where = f" WHERE table_schema = '{db}'" if db else ""

    if kind in ("most_records", "least_records"):
        # Rank tables by their loaded row counts; pick the extreme. Falls through
        # to normal SQL if no counts are available (e.g. a connector that didn't
        # populate row_count).
        counted = [(name, cnt) for name, cnt in tables if cnt is not None]
        if not counted:
            return False
        want_max = kind == "most_records"
        ranked = sorted(counted, key=lambda x: x[1], reverse=True)
        top_name, top_cnt = ranked[0] if want_max else ranked[-1]
        state.add_step("schema_analyzer", "Ranked tables by their loaded row counts (no SQL generated)", "📊")
        state.generated_sql = (
            "SELECT table_name, record_count FROM (per-table COUNT(*)) t "
            f"ORDER BY record_count {'DESC' if want_max else 'ASC'} LIMIT 1;"
        )
        state.results = {
            "columns": ["table_name", "record_count"],
            "rows": [[name, cnt] for name, cnt in ranked],
            "row_count": len(ranked),
            "total_rows": len(ranked),
            "execution_time_ms": 0.0,
            "query": state.generated_sql,
        }
        sup = "most" if want_max else "fewest"
        db_txt = f" in **{db}**" if db else ""
        state.answer = f"**{top_name}** has the {sup} records{db_txt} — **{top_cnt:,} rows**."
        return True

    state.add_step("schema_analyzer", "Answered directly from the loaded schema (no SQL generated)", "📊")

    if kind == "count_tables":
        state.generated_sql = f"SELECT COUNT(*) FROM information_schema.tables{where};"
        state.results = {
            "columns": ["table_name", "row_count"],
            "rows": [[name, cnt] for name, cnt in tables],
            "row_count": n,
            "total_rows": n,
            "execution_time_ms": 0.0,
            "query": state.generated_sql,
        }
        listing = "\n".join(f"- {name}" for name, _ in tables)
        where_txt = f" in **{db}**" if db else ""
        state.answer = f"There are **{n} tables**{where_txt}:\n\n{listing}"
    else:  # list_tables
        state.generated_sql = f"SELECT table_name FROM information_schema.tables{where};"
        state.results = {
            "columns": ["table_name", "row_count"],
            "rows": [[name, cnt] for name, cnt in tables],
            "row_count": n,
            "total_rows": n,
            "execution_time_ms": 0.0,
            "query": state.generated_sql,
        }
        listing = "\n".join(
            f"- {name}" + (f" ({cnt} rows)" if cnt is not None else "")
            for name, cnt in tables
        )
        where_txt = f" in **{db}**" if db else ""
        state.answer = f"There are **{n} tables**{where_txt}:\n\n{listing}"

    return True


# ── Conversational Short-Circuit ──────────────────────────────────────────────
# Greetings, thanks, and "what can you do" messages aren't data questions.
# Without this, a "hi" gets turned into an arbitrary "SELECT * FROM <first table>"
# which is confusing (and can surface serialization/perf issues). Answer these
# conversationally and skip the whole SQL pipeline.

_GREETING_RE = re.compile(
    r"^(hi+|hey+|hello+|hiya|yo|sup|howdy|greetings|namaste|"
    r"good\s+(morning|afternoon|evening|day)|"
    r"how\s+are\s+you|how'?s\s+it\s+going|what'?s\s+up|wassup)\b",
    re.I,
)
_THANKS_RE = re.compile(
    r"^(thanks|thank\s+you|thx|ty|cheers|appreciate\s+it|nice|cool|great|awesome|ok|okay)\b",
    re.I,
)
_HELP_RE = re.compile(
    r"\b(what\s+can\s+you\s+do|who\s+are\s+you|what\s+are\s+you|"
    r"how\s+do\s+(i|you)\s+work|what\s+do\s+you\s+do|your\s+capabilities)\b",
    re.I,
)


def _smalltalk_kind(question: str) -> Optional[str]:
    """Return 'greeting' / 'thanks' / 'help' for conversational messages, else None."""
    q = question.strip().lower().rstrip("!.? ")
    if not q:
        return None
    # Only treat SHORT messages as greetings/thanks so we don't swallow real
    # questions that happen to start with one (e.g. "ok now show me all orders").
    word_count = len(q.split())
    if _HELP_RE.search(q):
        return "help"
    if _THANKS_RE.search(q) and word_count <= 4:
        return "thanks"
    if _GREETING_RE.search(q) and word_count <= 5:
        return "greeting"
    return None


def _answer_smalltalk(state: DBAgentState) -> bool:
    """If the message is small talk, set state.answer directly and return True."""
    kind = _smalltalk_kind(state.question)
    if not kind:
        return False

    state.add_step("assistant", "Responding to a conversational message (no query needed)", "💬")

    if kind == "greeting":
        state.answer = (
            "👋 Hi! I'm your database assistant. Ask me anything about your connected "
            "database in plain English — for example:\n"
            "- *\"How many tables are there?\"*\n"
            "- *\"Show all tables and row counts\"*\n"
            "- *\"List the 10 most recent orders\"*\n"
            "- *\"Add a new row to ...\"* (I'll confirm before writing)\n\n"
            "What would you like to know?"
        )
    elif kind == "thanks":
        state.answer = (
            "You're welcome! 😊 Let me know if there's anything else you'd like to query."
        )
    else:  # help
        state.answer = (
            "I'm your **database assistant**. I can:\n"
            "- Answer questions about your data in plain English — I write the SQL for you\n"
            "- Summarize tables, counts, and trends\n"
            "- List tables and explain your schema\n"
            "- Run inserts / updates / deletes (read-only by default; I confirm before writing)\n\n"
            "Just describe what you want — e.g. *\"show the 5 newest customers\"*."
        )
    return True


# ── Agent Nodes ──────────────────────────────────────────────────────────────

async def detect_intent(state: DBAgentState) -> DBAgentState:
    """Classify the user's intent as READ / DML / DDL / ADMIN."""
    state.add_step("intent_detector", "Analyzing query intent...", "🎯")

    detector = IntentDetector()
    intent = await detector.detect(state.question)
    state.intent = intent
    state.requires_confirmation = intent.requires_confirmation

    state.add_step(
        "intent_detector",
        f"Intent: {intent.intent.value} / {intent.operation} "
        f"(risk: {intent.risk_level}, confirmation: {'required' if intent.requires_confirmation else 'not needed'})",
        "✅" if not intent.requires_confirmation else "⚠️",
    )
    return state


async def analyze_schema(state: DBAgentState, conn_manager: ConnectionManager) -> DBAgentState:
    """Load schemas for all selected connections and identify relevant tables."""
    state.add_step("schema_analyzer", "Loading database schemas...", "📋")

    for conn_id in state.connection_ids:
        try:
            schema = await conn_manager.get_schema(conn_id)
            state.schemas.append({
                "connection_id": conn_id,
                "database_name": schema.database_name,
                "connector_type": schema.connector_type,
                "duckdb_alias": schema.duckdb_alias,   # real DuckDB ATTACH alias
                "tables": [
                    {
                        "name": t.name,
                        "row_count": t.row_count,
                        "columns": [
                            {"name": c.name, "data_type": c.data_type,
                             "is_primary_key": c.is_primary_key,
                             "nullable": c.nullable,
                             "default_value": c.default_value,
                             "foreign_key": c.foreign_key,
                             "sample_values": getattr(c, "sample_values", []) or []}
                            for c in t.columns
                        ]
                    }
                    for t in schema.tables
                ]
            })
        except Exception as e:
            logger.warning(f"Schema load failed for {conn_id}: {e}")

    # Cross-DB federation: when 2+ connections are selected, attach them all into
    # one DuckDB session so the LLM can JOIN across them. Re-point each schema's
    # alias to the unique federation alias so generated SQL matches execution.
    if len(state.connection_ids) > 1 and len(state.schemas) > 1:
        try:
            specs = await conn_manager.get_federation_specs(state.connection_ids)
            by_conn = {sp.get("connection_id"): sp for sp in specs}
            for s in state.schemas:
                sp = by_conn.get(s.get("connection_id"))
                if sp:
                    # file-type sources have no schema prefix in their own connector,
                    # but in federation they become a real table alias.
                    s["duckdb_alias"] = sp["alias"]
            state.federation_specs = specs
            state.is_federated = len(specs) > 1
            if state.is_federated:
                state.add_step(
                    "schema_analyzer",
                    f"Cross-database mode: federated {len(specs)} connections "
                    f"({', '.join(sp['alias'] for sp in specs)})",
                    "🔗",
                )
        except Exception as e:
            logger.warning(f"Federation setup failed, falling back to single-connection: {e}")
            state.is_federated = False

    all_tables = []
    for s in state.schemas:
        for t in s.get("tables", []):
            all_tables.append(t["name"])
    state.relevant_tables = all_tables

    state.add_step(
        "schema_analyzer",
        f"Found {len(all_tables)} tables across {len(state.schemas)} database(s)",
        "✅"
    )
    return state


def _memory_context(state: DBAgentState) -> str:
    """Rendered recent-conversation block for prompts (empty if no session)."""
    from app.database_comm.conversation_memory import get_memory
    return get_memory().render(state.session_id)


async def classify_scope(state: DBAgentState) -> str:
    """Decide whether the question should be answered from the database (SQL) or
    as a general conversational/world-knowledge question.

    Returns 'database' or 'general'. Defaults to 'database' on any failure so the
    existing SQL pipeline behaviour is preserved when the classifier is unsure.
    """
    table_names: list[str] = []
    for s in state.schemas:
        for t in s.get("tables", []):
            table_names.append(t["name"])
    tables_preview = ", ".join(table_names[:60]) if table_names else "(none)"

    mem = _memory_context(state)
    mem_block = f"\n{mem}\n" if mem else ""

    prompt = f"""Classify the user's message into exactly one category.

- "database": asks about data, records, rows, counts, tables, schema, or anything
  answerable by querying the connected database below. Follow-ups that refer to a
  previous query/result ("those", "that table", "only the 2024 ones") are "database".
- "general": general knowledge, world facts, math, coding help, opinions,
  chit-chat, or anything NOT about the connected database's data.

Connected database tables: {tables_preview}
{mem_block}
User message: "{state.question}"

Reply with ONLY one word: database OR general"""

    try:
        gateway = LLMGateway.get_instance()
        result = await gateway.generate(
            prompt=prompt,
            system_instruction="You are a precise router. Reply with exactly one word: 'database' or 'general'.",
            temperature=0.0,
            max_tokens=512,  # reasoning models need headroom before the 1-word answer
            task_type=TaskType.CLASSIFY,
        )
        decision = (result or "").strip().lower()
        return "general" if "general" in decision else "database"
    except Exception as e:
        logger.warning(f"Scope classification failed, defaulting to database: {e}")
        return "database"


async def answer_general(state: DBAgentState) -> DBAgentState:
    """Answer a non-database question conversationally via the LLM."""
    state.add_step("assistant", "Answering as a general question (no database query needed)", "💬")
    mem = _memory_context(state)
    prompt = f"{mem}\n\nUser question: {state.question}" if mem else state.question
    try:
        gateway = LLMGateway.get_instance()
        answer = await gateway.generate(
            prompt=prompt,
            system_instruction=(
                "You are a helpful, friendly AI assistant. Answer the user's question "
                "clearly and accurately using markdown. Be concise. You are also connected "
                "to the user's database, so if it's relevant you may remind them they can "
                "ask questions about their data."
            ),
            temperature=0.4,
            max_tokens=800,
            task_type=TaskType.GENERAL,
        )
        state.answer = (answer or "").strip()
        state.add_step("assistant", "Answer generated", "✅")
    except Exception as e:
        state.error = f"General answer failed: {str(e)}"
        state.add_step("assistant", f"Failed: {str(e)[:100]}", "❌")
    return state


async def _glossary_block(state: DBAgentState) -> str:
    """Semantic layer: business terms → authoritative definitions/metrics/joins/synonyms
    for the selected connections. Injecting this makes 'revenue', 'top customers', 'USA'
    etc. compile to the SAME correct SQL every time instead of the model guessing."""
    from app.database_comm.metadata_store import get_glossary
    terms: dict = {}
    for cid in (state.connection_ids or []):
        try:
            terms.update(await get_glossary(cid) or {})
        except Exception as e:
            logger.debug(f"glossary load failed for {cid}: {e}")
    if not terms:
        return ""
    lines = ["\nBUSINESS GLOSSARY (AUTHORITATIVE — when the question uses any of these terms, "
             "use the exact definition/metric/join/value below; do NOT re-derive it):"]
    for term, definition in terms.items():
        lines.append(f"  • {term}: {definition}")
    return "\n".join(lines) + "\n"


async def _metrics_block(state: DBAgentState) -> str:
    """Certified metrics — the governed half of the semantic layer.

    A glossary term is prose the model still has to translate; a CERTIFIED METRIC is the
    SQL itself, plus the rules that silently produce wrong answers when missed: the
    required filters (e.g. exclude refunds), the join path, and the grain (what one row
    means — the fan-out that double-counts totals). Stated this way, "revenue" compiles
    to the same expression every time instead of being re-derived per question.
    """
    from app.database_comm.metadata_store import get_metrics
    metrics: list[dict] = []
    for cid in (state.connection_ids or []):
        try:
            metrics.extend(await get_metrics(cid) or [])
        except Exception as e:
            logger.debug(f"metrics load failed for {cid}: {e}")
    if not metrics:
        return ""

    lines = ["\nCERTIFIED METRICS (AUTHORITATIVE — if the question asks for one of these "
             "(or a synonym), you MUST use its exact expression, filters and join path. "
             "Do NOT invent your own formula, and do NOT drop the filters):"]
    for m in metrics:
        parts = [f"  • {m['name']} = {m['sql_expr']}"]
        if m.get("base_table"):
            parts.append(f"      FROM: {m['base_table']}")
        if m.get("joins"):
            parts.append(f"      JOIN: {m['joins']}")
        if m.get("filters"):
            parts.append(f"      REQUIRED FILTER: {m['filters']}")
        if m.get("grain"):
            parts.append(f"      GRAIN: {m['grain']} — do not double-count across joins")
        if m.get("synonyms"):
            parts.append(f"      also called: {m['synonyms']}")
        if m.get("description"):
            parts.append(f"      note: {m['description']}")
        lines.extend(parts)
    return "\n".join(lines) + "\n"


async def generate_sql(state: DBAgentState) -> DBAgentState:
    """Use LLM to generate SQL from natural language question + schema context."""
    state.add_step("query_generator", "Generating SQL from your question...", "🤖")

    # F1: on large schemas, send only the question-relevant tables (RAG schema
    # linking); small schemas get the full schema unchanged.
    schema_text = await _schema_text_for_question(state, state.question)
    intent = state.intent

    # Determine dialect constraints based on intent and schemas
    connector_types = {s.get("connector_type", "").lower() for s in state.schemas}
    is_sqlite = "sqlite" in connector_types

    dialect_instruction = "You are a DuckDB SQL expert."
    if intent and intent.is_write and is_sqlite:
        dialect_instruction = (
            "You are an SQLite expert. CRITICAL: For INSERT, UPDATE, DELETE statements, "
            "you MUST use pure standard SQLite syntax because writes are executed directly against SQLite, not DuckDB. "
            "DO NOT use PostgreSQL-style type casting (like ::BIGINT or ::INT). "
            "DO NOT use DuckDB-specific functions (like generate_series). Use standard SQLite features only."
        )

    mem = _memory_context(state)
    mem_block = f"\n{mem}\n" if mem else ""

    glossary_block = await _glossary_block(state)
    # Certified metrics go AFTER the glossary: prose definitions first, then the
    # authoritative SQL that overrides them where both mention the same term.
    metrics_block = await _metrics_block(state)

    fed_block = ""
    if state.is_federated:
        fed_block = (
            "\nCROSS-DATABASE MODE: the tables below come from MULTIPLE attached databases, "
            "each under its own alias. You CAN JOIN across them using their qualified names "
            "(alias.table or alias.schema.table exactly as shown). Treat them as one database.\n"
        )

    steps_block = ""
    if state.step_results:
        lines = ["\nRESULTS FROM PREVIOUS STEPS (build the next query on these facts):"]
        for i, sr in enumerate(state.step_results, 1):
            lines.append(f"  Step {i} SQL: {sr.get('sql', '')}")
            lines.append(f"  Step {i} returned: {sr.get('summary', '')}")
        steps_block = "\n".join(lines) + "\n"

    # Build intent-aware prompt
    if intent and intent.is_write:
        ddl_rule = ""
        if intent.intent == QueryIntent.DDL or intent.operation in (
            "CREATE TABLE", "ALTER TABLE", "DROP TABLE"
        ):
            ddl_rule = (
                "\n7. DDL RULES:"
                "\n   - Use standard SQL DDL valid for the target engine shown in the schema."
                "\n   - CREATE TABLE: pick sensible column types and declare a PRIMARY KEY."
                "\n   - Qualify the table with its alias exactly as shown in the schema."
            )
        pk_rule = (
            "\n6. PRIMARY KEY / AUTO-INCREMENT RULE (CRITICAL to avoid UNIQUE constraint errors):"
            "\n   - NEVER hardcode integer primary key values like 1, 2, 3 — these likely already exist!"
            "\n   - For SQLite tables with an INTEGER PRIMARY KEY, OMIT the PK column entirely — SQLite auto-assigns it."
            "\n   - If you MUST supply PK values (e.g. composite PK), use a subquery:"
            "\n     (SELECT COALESCE(MAX(pk_column), 0) + row_number FROM table)"
            "\n   - Example for inserting 5 rows into invoices (InvoiceId is INTEGER PRIMARY KEY):"
            "\n     INSERT INTO invoices (CustomerId, InvoiceDate, ...) VALUES (1, '2024-01-01', ...), ..."
            "\n     -- Notice: InvoiceId is NOT listed — SQLite assigns it automatically."
        ) if is_sqlite else ""
        fk_rule = (
            "\n8. FOREIGN KEY RULE (CRITICAL — avoid FK constraint failures):"
            "\n   - When inserting into a table with foreign key columns (marked '-> ref_table.ref_col' in the schema),"
            "\n     you MUST use values that ACTUALLY EXIST in the referenced table."
            "\n   - NEVER guess or hardcode FK values like 1, 2, 3 — they may not exist!"
            "\n   - Use a subquery to pick a valid value, for example:"
            "\n     (SELECT id FROM ref_table LIMIT 1)"
            "\n   - Or use (SELECT id FROM ref_table ORDER BY RAND() LIMIT 1) for variety."
            "\n   - If the referenced table might be empty, make the FK column NULL if it's nullable."
        )
        intent_instruction = f"""
The user wants to perform a {intent.operation} operation.
Generate the appropriate {intent.operation} SQL statement.
You ARE allowed to generate {intent.operation} statements — this has been pre-authorized.
{pk_rule}{ddl_rule}{fk_rule}
"""
    else:
        intent_instruction = """
Generate a SELECT query to answer the user's question.
"""

    prompt = f"""{dialect_instruction} Generate a single SQL query that answers the user's question.

DATABASE SCHEMA:
{schema_text}
{fed_block}{glossary_block}{metrics_block}{mem_block}{steps_block}
OPERATION TYPE: {intent.operation if intent else 'SELECT'}
{intent_instruction}

CRITICAL RULES — follow these exactly:
1. ALWAYS reference tables using the full qualified name: alias.table_name
   - Correct:   SELECT * FROM sakila_master.payment LIMIT 10
   - WRONG:     SELECT * FROM payment
   - WRONG:     SELECT '/path/to/file.db' AS table_name
2. For SELECT queries: add LIMIT 200 unless the user asks for aggregation/counts only
3. Return ONLY the SQL query — no explanations, no markdown code fences
4. For counting rows across tables use subqueries, not file paths
5. When the user asks about "tables", query the schema info already provided above
6. If the question refers to a previous result ("those", "that", "them"), use the
   recent conversation and previous-step results above to resolve it.

USER QUESTION: {state.question}

{f'PREVIOUS ERROR (fix this): {state.validation_error}' if state.validation_error else ''}
{f'SCHEMA CONTEXT FOR ERROR: {schema_text[:500]}' if state.validation_error else ''}

SQL:"""

    try:
        gateway = LLMGateway.get_instance()
        system_instruction_txt = (
            f"{dialect_instruction} Generate precise, efficient SQL queries. "
            f"ALWAYS use the full qualified table name (alias.table_name) as shown in the schema. "
            f"Never use file paths as table names. Return only the SQL query, nothing else."
            f"{' You are generating a ' + intent.operation + ' statement.' if intent and intent.is_write else ''}"
        )
        sql = await gateway.generate(
            prompt=prompt,
            system_instruction=system_instruction_txt,
            temperature=0.05,
            max_tokens=1500,  # avoid truncating long queries into invalid SQL
            task_type=TaskType.CODE,
        )
        # Clean up any accidental markdown fences
        sql = sql.strip()
        sql = re.sub(r'^```(?:sql)?\s*', '', sql, flags=re.IGNORECASE)
        sql = re.sub(r'\s*```$', '', sql)
        sql = sql.strip()

        state.generated_sql = sql
        state.add_step("query_generator", f"Generated SQL:\n{sql}", "💾")
    except Exception as e:
        state.error = f"SQL generation failed: {str(e)}"
        state.add_step("query_generator", f"Failed: {str(e)[:100]}", "❌")

    return state


async def validate_sql(state: DBAgentState) -> DBAgentState:
    """Sanitize and validate the generated SQL via the security layer."""
    state.add_step("validator", "Validating SQL for safety...", "🔒")

    intent = state.intent
    is_read_only = intent is None or intent.intent == QueryIntent.READ

    try:
        # F6: Cross-check — if intent says READ but the SQL is actually a write,
        # upgrade to write mode and force confirmation.
        sql_class = classify_sql(state.generated_sql)
        if is_read_only and sql_class in ("DML", "DDL", "DCL", "TCL"):
            logger.warning(
                f"Intent said READ but classify_sql says {sql_class} — "
                f"upgrading to write mode. SQL: {state.generated_sql[:100]}"
            )
            state.add_step(
                "validator",
                f"⚠️ SQL classification mismatch: intent=READ but SQL is {sql_class}. "
                f"Treating as a write operation (confirmation will be required).",
                "⚠️",
            )
            is_read_only = False
            # Patch the intent so downstream confirmation logic works correctly
            if state.intent:
                state.intent = IntentResult(
                    intent=QueryIntent.DML if sql_class == "DML" else QueryIntent.DDL,
                    operation=sql_class,
                    risk_level="high",
                    summary=f"SQL classified as {sql_class} (overridden from READ)",
                    requires_confirmation=True,
                )
            else:
                state.intent = IntentResult(
                    intent=QueryIntent.DML if sql_class == "DML" else QueryIntent.DDL,
                    operation=sql_class,
                    risk_level="high",
                    summary=f"SQL classified as {sql_class}",
                    requires_confirmation=True,
                )

        sanitized = QuerySanitizer.sanitize(state.generated_sql, read_only=is_read_only)
        state.generated_sql = sanitized
        state.sql_valid = True
        state.validation_error = ""

        # For write operations, perform safety analysis
        if not is_read_only:
            safety = QuerySanitizer.analyze_impact(sanitized)
            state.safety_analysis = safety

            if not safety.is_safe:
                state.sql_valid = False
                state.validation_error = safety.blocked_reason or "Operation blocked by safety rules"
                state.add_step("validator", f"Blocked: {state.validation_error}", "🚫")
                return state

            state.add_step(
                "validator",
                f"SQL validated — {state.intent.operation if state.intent else 'WRITE'} operation, "
                f"risk: {safety.risk_level.value}, "
                f"{'confirmation required' if state.intent and state.intent.requires_confirmation else 'safe to execute'}",
                "⚠️" if safety.risk_level in (RiskLevel.HIGH, RiskLevel.CRITICAL) else "✅",
            )
        else:
            state.add_step("validator", "SQL validated — read-only, safe to execute", "✅")

    except ValueError as e:
        state.sql_valid = False
        state.validation_error = str(e)
        state.add_step("validator", f"Validation failed: {str(e)}", "⚠️")

    return state


async def execute_sql(
    state: DBAgentState,
    conn_manager: ConnectionManager,
    read_only: bool = True,
) -> DBAgentState:
    """Execute the validated SQL via DuckDB federation."""
    state.add_step("executor", "Executing query...", "⚡")

    conn_id = state.connection_ids[0] if state.connection_ids else None
    if not conn_id:
        state.error = "No connection selected"
        return state

    try:
        start = time.perf_counter()

        if read_only:
            # Cross-DB reads run against the federated session; single-connection
            # reads use the owning connector. (Writes always go single-connection.)
            if state.is_federated and state.federation_specs:
                result = await conn_manager.execute_federated_query(
                    specs=state.federation_specs, sql=state.generated_sql,
                    page=1, page_size=200,
                )
            else:
                result = await conn_manager.execute_query(
                    conn_id=conn_id, sql=state.generated_sql,
                    page=1, page_size=200,
                )
            elapsed = (time.perf_counter() - start) * 1000
            state.results = {
                "columns": result.columns,
                "rows": result.rows,
                "row_count": result.row_count,
                "total_rows": result.total_rows,
                "execution_time_ms": elapsed,
                "query": result.query,
            }
        else:
            # Write operation — use execute_write
            write_result = await conn_manager.execute_write(
                conn_id=conn_id, sql=state.generated_sql,
            )
            elapsed = (time.perf_counter() - start) * 1000
            state.results = {
                "columns": ["affected_rows", "operation", "success", "message"],
                "rows": [[
                    write_result.affected_rows,
                    write_result.operation,
                    write_result.success,
                    write_result.message,
                ]],
                "row_count": 1,
                "total_rows": 1,
                "execution_time_ms": elapsed,
                "query": state.generated_sql,
                "is_write": True,
                "affected_rows": write_result.affected_rows,
                "write_operation": write_result.operation,
            }

        state.execution_time_ms = elapsed
        if read_only:
            row_info = f" — {state.results.get('row_count', 0)} rows returned"
        else:
            row_info = f" — {state.results.get('affected_rows', 0)} rows affected"
        state.add_step(
            "executor",
            f"Query {'executed' if read_only else 'applied'} "
            f"in {elapsed:.1f}ms{row_info}",
            "✅"
        )
    except Exception as e:
        state.error = f"Execution failed: {str(e)}"
        state.add_step("executor", f"Error: {str(e)[:100]}", "❌")

    return state


async def format_results(state: DBAgentState) -> DBAgentState:
    """Use LLM to generate a natural language summary of the query results."""
    if not state.results or state.error:
        return state

    state.add_step("formatter", "Summarizing results...", "✍️")

    is_write = state.results.get("is_write", False)

    if is_write:
        # Format write operation results
        affected = state.results.get("affected_rows", 0)
        operation = state.results.get("write_operation", "WRITE")
        state.answer = (
            f"**{operation}** operation completed successfully.\n"
            f"- **{affected}** row(s) affected\n"
            f"- Query executed in {state.execution_time_ms:.1f}ms"
        )
        state.add_step("formatter", "Write result formatted", "✅")
        return state

    # Format read results
    preview_rows = state.results["rows"][:15]
    columns = state.results["columns"]
    row_count = state.results["row_count"]

    # F4: attach a dynamic chart recommendation for this read result. The recommender
    # never raises (table fallback contract); guard the import too so charts can never
    # break the request path.
    try:
        from app.database_comm.charts import chart_for_results
        state.results["chart"] = chart_for_results(
            # OR the ORIGINAL prompt in so a top-level "give me charts" is honoured even
            # though the agent's generated sub-question rarely mentions charts.
            question=f"{state.user_intent or ''} {state.question}".strip(),
            sql=state.generated_sql,
            operation="DQL",
            columns=columns,
            rows=state.results["rows"],
        )
    except Exception as e:
        logger.debug(f"Chart recommendation skipped: {e}")

    results_text = f"Columns: {', '.join(columns)}\n"
    results_text += f"Total rows returned: {row_count}\n"
    results_text += "Sample data:\n"
    for row in preview_rows:
        results_text += "  " + " | ".join(str(v) if v is not None else "NULL" for v in row) + "\n"

    # Multi-step: include earlier steps so the answer reflects the whole chain.
    steps_text = ""
    if len(state.step_results) > 1:
        lines = ["This answer combines multiple query steps:"]
        for i, sr in enumerate(state.step_results, 1):
            lines.append(f"  Step {i}: {sr.get('sql','')} -> {sr.get('summary','')}")
        steps_text = "\n".join(lines) + "\n"

    prompt = f"""You are a helpful data analyst. Summarize the SQL query results to answer the user's question.

USER QUESTION: {state.question}
SQL EXECUTED: {state.generated_sql}
ROWS RETURNED: {row_count}
{steps_text}
RESULTS:
{results_text}

Write a clear, friendly answer:
- Start with a direct answer to the question
- Use **bold** for important numbers and names
- Use bullet points if listing multiple items
- Mention exact values from the data
- Keep it concise (3-6 sentences or bullet points)
- Do NOT repeat the SQL query
- Do NOT say "Based on the query results" — just answer directly"""

    try:
        gateway = LLMGateway.get_instance()
        answer = await gateway.generate(
            prompt=prompt,
            system_instruction=(
                "You are a friendly data analyst who explains query results clearly. "
                "Use markdown formatting: **bold** for key numbers, bullet points for lists. "
                "Be direct and specific. Never mention SQL or database internals."
            ),
            temperature=0.3,
            max_tokens=400,
            task_type=TaskType.SYNTHESIZE,
        )
        state.answer = answer.strip()
        state.add_step("formatter", "Answer generated", "✅")
    except Exception as e:
        state.answer = f"Query returned **{row_count} rows** with columns: {', '.join(columns)}."
        state.add_step("formatter", f"LLM summary failed, using fallback: {str(e)[:60]}", "⚠️")

    return state


# ── Multi-Step (Agentic) Read Helpers ─────────────────────────────────────────

def _summarize_results(results: Optional[dict], max_rows: int = 5) -> str:
    """Compact one-line summary of a result set for step memory / planning."""
    if not results:
        return "no results"
    cols = results.get("columns", [])
    rows = results.get("rows", [])
    n = results.get("row_count", len(rows))
    sample = "; ".join(", ".join(str(v) for v in r) for r in rows[:max_rows])
    out = f"{n} row(s); columns: {', '.join(map(str, cols))}"
    if sample:
        out += f"; sample: {sample[:400]}"
    return out


def _is_empty_result(results: Optional[dict]) -> bool:
    """True if the query ran fine but returned zero rows."""
    if not isinstance(results, dict):
        return False
    rows = results.get("rows")
    return (results.get("row_count") == 0) or (isinstance(rows, list) and len(rows) == 0)


# Hint fed back to SQL generation when a filtered query returns 0 rows — the usual
# cause is the filter value not matching how the data is actually stored.
_EMPTY_RESULT_HINT = (
    "The previous query executed successfully but returned 0 ROWS. This almost always means a "
    "filter VALUE does not match how the data is stored — e.g. 'USA' vs 'United States', different "
    "case or spacing, an abbreviation, or the wrong column. Do NOT repeat the same filter. Instead "
    "match case-insensitively and loosely: use LOWER(col) LIKE LOWER('%value%') (or the DB's "
    "equivalent), try common alternative spellings/synonyms, or widen the condition. If you are "
    "unsure of the stored value, prefer a LIKE match over strict equality."
)


async def _read_step(state: DBAgentState, conn_manager: ConnectionManager) -> bool:
    """Run ONE read step (generate → validate → execute) with retries.

    Mutates state; returns True on success, False on unrecoverable error.
    Self-corrects on: (1) invalid SQL, (2) DB execution errors — by feeding the real
    error back — and (3) empty results from a likely value/format mismatch.
    Does not yield — callers stream by slicing state.thinking_steps.
    """
    for attempt in range(state.max_retries + 1):
        state.retry_count = attempt
        await generate_sql(state)
        if state.error:
            return False
        await validate_sql(state)
        if not state.sql_valid:
            if attempt < state.max_retries:
                state.add_step("agent", f"Retrying SQL generation (attempt {attempt + 2})...", "🔄")
                continue
            state.error = f"SQL validation failed after {state.max_retries + 1} attempts"
            return False
        await execute_sql(state, conn_manager, read_only=True)
        if state.error and "Execution failed" in state.error:
            if attempt < state.max_retries:
                state.validation_error = state.error
                state.error = None
                state.add_step("agent", f"Retrying after execution error (attempt {attempt + 2})...", "🔄")
                continue
            return False
        # Empty-result self-correction: a FILTERED query that returns nothing is usually
        # a value mismatch — re-examine the values and retry once (never loops forever;
        # if it's still empty afterward we accept it and report "no matching data").
        if (_is_empty_result(state.results)
                and "where" in (state.generated_sql or "").lower()
                and state.empty_retries < state.max_empty_retries
                and attempt < state.max_retries):
            state.empty_retries += 1
            state.validation_error = _EMPTY_RESULT_HINT
            state.add_step("agent", "0 rows — re-checking the filter values and retrying", "🔎")
            continue
        return True
    return False


async def _need_more_steps(state: DBAgentState) -> bool:
    """Ask the LLM whether another query is needed to fully answer the question."""
    lines = [f"Step {i}: {sr.get('sql','')} -> {sr.get('summary','')}"
             for i, sr in enumerate(state.step_results, 1)]
    prompt = (
        f"User question: {state.question}\n\n"
        f"Queries run so far and their results:\n" + "\n".join(lines) +
        "\n\nIs MORE data from another SQL query needed to FULLY answer the question? "
        "If the question is already answerable from the results above, say no. "
        "Reply with ONLY 'yes' or 'no'."
    )
    try:
        gateway = LLMGateway.get_instance()
        out = await gateway.generate(
            prompt=prompt,
            system_instruction="You decide if another query is needed. Reply only 'yes' or 'no'.",
            temperature=0.0, max_tokens=512, task_type=TaskType.CLASSIFY,
        )
        return (out or "").strip().lower().startswith("y")
    except Exception:
        return False


# ── Persistent History / Audit Log (F2) ───────────────────────────────────────
# Strong refs to in-flight background log tasks so they aren't GC'd mid-write.
_history_tasks: set = set()


async def _persist_history(state: "DBAgentState", status: str = "completed") -> None:
    """Best-effort write of this turn to the persistent query_log (F2). Never raises.

    Stores a JSON snapshot of the result (columns + rows) so the turn can later be
    re-displayed in the History panel and exported to CSV/XLSX (F3). Tenant-scoped
    by the owning connection_id (the first selected connection)."""
    try:
        from app.database_comm import metadata_store
        conn_id = state.connection_ids[0] if state.connection_ids else None
        results = state.results or None
        snapshot = None
        rows_returned = 0
        if results:
            snapshot = {"columns": results.get("columns", []), "rows": results.get("rows", [])}
            rows_returned = results.get("row_count", len(results.get("rows", []) or []))
        await metadata_store.log_query(
            connection_id=conn_id,
            session_id=state.session_id,
            question=state.question,
            sql=state.generated_sql or "",
            status=status,
            rows_returned=rows_returned,
            result_rows=snapshot,
            intent=(state.intent.intent.value if state.intent else None),
            operation=(state.intent.operation if state.intent else None),
            execution_time_ms=state.execution_time_ms,
        )
    except Exception as e:
        logger.debug(f"History log skipped: {e}")


def _fire_history(state: "DBAgentState", status: str = "completed") -> None:
    """Schedule a best-effort history write without blocking the response path."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(_persist_history(state, status))
    _history_tasks.add(task)
    task.add_done_callback(_history_tasks.discard)


def _save_turn(state: DBAgentState) -> None:
    """Persist this exchange to conversation memory for follow-ups."""
    _fire_history(state)  # F2: also record it in the persistent audit log
    try:
        from app.database_comm.conversation_memory import get_memory, Turn
        if not state.session_id:
            return
        summary = _summarize_results(state.results) if state.results else ""
        get_memory().add(state.session_id, Turn(
            question=state.question,
            sql=state.generated_sql,
            answer=state.answer or "",
            result_summary=summary,
            intent=state.intent.intent.value if state.intent else "READ",
        ))
    except Exception as e:
        logger.debug(f"Memory save skipped: {e}")


# ── Cross-table Value Locator (F5) ────────────────────────────────────────────
# "Which table contains 'INV-2024-001'?" — searches the DATA, not the schema.

_LOCATE_RE = re.compile(
    r"\b(which tables?|what tables?|in which table|where (?:is|are|does|do|can i find)|"
    r"find (?:the )?table|locate)\b",
    re.IGNORECASE,
)
_BINARY_TYPES = ("BLOB", "BINARY", "BYTEA", "IMAGE")
_NUMERIC_TYPES = ("INT", "DEC", "NUM", "REAL", "FLOA", "DOUB", "MONEY")

# Superlative / aggregation words. "Which table has the MOST records" is an
# analytical question (rank tables by size), NOT a request to find the literal
# value "most" in the data. Without this guard the locator extracts the
# superlative as a value and returns a nonsense "couldn't find maximum" answer.
_SUPERLATIVE_RE = re.compile(
    r"\b(most|least|max(?:imum)?|min(?:imum)?|highest|lowest|largest|smallest|"
    r"biggest|fewest|greatest|top|bottom|maximum|minimum)\b",
    re.IGNORECASE,
)


def _try_number(v):
    """Return v as int/float if it looks numeric, else None (bools excluded)."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    s = str(v).strip().replace(",", "")
    if not s:
        return None
    try:
        return int(s) if re.fullmatch(r"-?\d+", s) else float(s)
    except ValueError:
        return None


def detect_locate_intent(question: str) -> Optional[str]:
    """If the question asks 'which table contains X / where is X', return the value to
    locate; else None. Conservative — needs a locate phrase AND an extractable value
    (quoted text preferred) so normal questions are never hijacked."""
    if not question or not _LOCATE_RE.search(question):
        return None
    # A quoted value is an explicit lookup ("which table has 'INV-2024'") — honor it.
    m = re.search(r"[\"'‘’“”]([^\"'‘’“”]+)", question)
    if m:
        return m.group(1).strip()
    # Superlative phrasing ("most/maximum/fewest records") is an analytical
    # question, not a value lookup — let the normal SQL/metadata path handle it.
    if _SUPERLATIVE_RE.search(question):
        return None
    m = re.search(r"(?:contains?|holds?|has|value|equal to|=)\s+(.+)$", question, re.IGNORECASE)
    if m:
        val = m.group(1).strip().rstrip("?.! ").strip()
        val = re.sub(r"\s+(?:in|across|the|all|whole|entire|database|tables?|records?)\b.*$",
                     "", val, flags=re.IGNORECASE).strip()
        return val or None
    return None


def _sql_str_literal(v: str) -> str:
    """Safely embed a string as a SQL literal (double single-quotes). The value is
    user-supplied, so this is the injection guard for the read-only locate scan."""
    return "'" + str(v).replace("'", "''") + "'"


def _locate_table_ref(schema, table_name: str) -> str:
    """Qualified, double-quoted table reference matching `_build_schema_text` so the
    SQL runs against the right connector (SQLite strips the alias; MySQL/federated
    resolve it via DuckDB)."""
    raw_alias = getattr(schema, "duckdb_alias", None)
    if raw_alias is None:
        raw_alias = (getattr(schema, "database_name", None)
                     or getattr(schema, "connector_type", None) or "db")
        alias = str(raw_alias).replace(" ", "_").replace("-", "_")
        return f'{alias}."{table_name}"'
    if raw_alias == "":
        return f'"{table_name}"'
    alias = str(raw_alias).replace(" ", "_").replace("-", "_")
    return f'{alias}."{table_name}"'


def _format_locate_answer(result: dict) -> str:
    groups = result.get("groups", [])
    val = result.get("value", "")
    if not groups:
        return (f"I couldn't find **{val}** in any table "
                f"({result.get('tables_searched', 0)} searched).")
    lines = [f"Found **{val}** in **{len(groups)}** table(s):"]
    for g in groups:
        cols = ", ".join(g.get("columns") or []) or "?"
        lines.append(f"- **{g['table']}** — column(s): {cols} ({g.get('rowcount', 0)} row(s))")
    if result.get("truncated"):
        lines.append("\n_(results truncated at the global cap)_")
    return "\n".join(lines)


# ── Main Agent Runner ────────────────────────────────────────────────────────

class DBAgent:
    """
    Intent-aware DB agent: Detect → Analyze → Generate → Validate → (Confirm) → Execute → Format.
    With retry loop on validation/execution failures.
    """

    def __init__(self, conn_manager: ConnectionManager):
        self.conn_manager = conn_manager

    async def run(
        self, question: str, connection_ids: list[str], session_id: Optional[str] = None
    ) -> DBAgentState:
        """Execute the full NL-to-SQL pipeline (non-streaming)."""
        state = DBAgentState(question=question, connection_ids=connection_ids, session_id=session_id)

        # Conversational short-circuit: greetings / thanks / help need no SQL.
        if _answer_smalltalk(state):
            _save_turn(state)
            return state

        # Step 1: Detect intent
        state = await detect_intent(state)

        # Step 2: Analyze schema
        state = await analyze_schema(state, self.conn_manager)
        if not state.schemas:
            state.error = "No schemas loaded — check connections"
            return state

        # Route: general (non-database) questions are answered conversationally.
        if await classify_scope(state) == "general":
            await answer_general(state)
            _save_turn(state)
            return state

        # Short-circuit: answer table-metadata questions from the loaded schema.
        if _answer_metadata_question(state):
            _save_turn(state)
            return state

        is_write = bool(state.intent and state.intent.is_write)

        if is_write:
            # ── Write path: single statement → validate → confirmation gate ──
            for attempt in range(state.max_retries + 1):
                state.retry_count = attempt
                await generate_sql(state)
                if state.error:
                    return state
                await validate_sql(state)
                if not state.sql_valid:
                    if attempt < state.max_retries:
                        state.add_step("agent", f"Retrying SQL generation (attempt {attempt + 2})...", "🔄")
                        continue
                    state.error = f"SQL validation failed after {state.max_retries + 1} attempts"
                    return state

                if _confirmation_required(state.intent, state.safety_analysis):
                    _create_pending(state)
                    state.add_step("confirmation", "Waiting for your confirmation before executing", "⏸️")
                    return state

                await execute_sql(state, self.conn_manager, read_only=False)
                if state.error and "Execution failed" in state.error:
                    if attempt < state.max_retries:
                        state.validation_error = state.error
                        state.error = None
                        state.add_step("agent", f"Retrying after execution error (attempt {attempt + 2})...", "🔄")
                        continue
                    return state
                break
        else:
            # ── Multi-step read path: chain queries until the question is answered ──
            max_steps = max(1, getattr(get_settings(), "db_agent_max_steps", 6))
            for step in range(max_steps):
                state.steps_taken = step + 1
                state.validation_error = ""
                if not await _read_step(state, self.conn_manager):
                    return state
                state.step_results.append({
                    "sql": state.generated_sql,
                    "summary": _summarize_results(state.results),
                    "results": state.results,
                })
                if step + 1 >= max_steps:
                    break
                if not await _need_more_steps(state):
                    break

        # Trust layer: verify the read before synthesizing (non-streaming path).
        if not is_write and state.results:
            try:
                from app.database_comm.trust import build_trust_report
                state.trust_report = await build_trust_report(state, self.conn_manager)
            except Exception as e:
                logger.debug(f"trust report skipped: {e}")

        # Format results / synthesize
        state = await format_results(state)
        _save_turn(state)
        return state

    async def locate_value(
        self, value, connection_ids: list[str], mode: str = "exact",
        per_table_limit: int = 50, max_total: int = 500,
    ) -> dict:
        """F5 — find which tables/columns contain a value, with the matching rows.

        Type-aware (skips binary columns; numeric vs text), index-friendly in 'exact'
        mode (col = value) vs 'contains' (CAST AS TEXT LIKE %value%), per-table LIMIT +
        a global cap so it scales on large DBs. Parameter-safe (the value is escaped as a
        SQL literal) and read-only. Works per connection through the existing connectors."""
        value = str(value)
        vnum = _try_number(value)
        is_num = vnum is not None

        groups: list[dict] = []
        total = searched = 0
        truncated = False

        for cid in connection_ids:
            if truncated:
                break
            try:
                schema = await self.conn_manager.get_schema(cid)
            except Exception as e:
                logger.warning(f"locate: schema load failed for {cid}: {e}")
                continue

            for t in schema.tables:
                text_cols, num_cols = [], []
                for c in t.columns:
                    typ = (c.data_type or "").upper()
                    if any(k in typ for k in _BINARY_TYPES):
                        continue  # never scan binary/blob columns
                    if any(k in typ for k in _NUMERIC_TYPES):
                        num_cols.append(c.name)
                    else:
                        text_cols.append(c.name)

                conds: list[str] = []
                if mode == "contains":
                    needle = _sql_str_literal(f"%{value}%")
                    for col in text_cols:
                        conds.append(f'CAST("{col}" AS TEXT) LIKE {needle}')
                else:  # exact (index-friendly)
                    if text_cols:
                        lit = _sql_str_literal(value)
                        conds.append("(" + " OR ".join(f'"{c}" = {lit}' for c in text_cols) + ")")
                    if is_num and num_cols:
                        conds.append("(" + " OR ".join(f'"{c}" = {vnum}' for c in num_cols) + ")")
                if not conds:
                    continue

                ref = _locate_table_ref(schema, t.name)
                sql = f"SELECT * FROM {ref} WHERE {' OR '.join(conds)} LIMIT {int(per_table_limit)}"
                searched += 1
                try:
                    res = await self.conn_manager.execute_query(
                        conn_id=cid, sql=sql, page=1, page_size=per_table_limit,
                    )
                except Exception as e:
                    logger.debug(f"locate scan failed on {t.name}: {e}")
                    continue

                rows = res.rows or []
                if not rows:
                    continue
                cols = res.columns or []
                col_index = {c: i for i, c in enumerate(cols)}

                matched = set()
                for r in rows:
                    for col in text_cols + num_cols:
                        idx = col_index.get(col)
                        if idx is None or r[idx] is None:
                            continue
                        cell = r[idx]
                        if mode == "contains":
                            if value.lower() in str(cell).lower():
                                matched.add(col)
                        elif str(cell) == value or (is_num and _try_number(cell) == vnum):
                            matched.add(col)

                groups.append({
                    "table": t.name,
                    "connection_id": cid,
                    "columns": sorted(matched),
                    "rowcount": len(rows),
                    "result": {"columns": cols, "rows": rows, "row_count": len(rows)},
                })
                total += len(rows)
                if total >= max_total:
                    truncated = True
                    break

        return {
            "value": value, "mode": mode, "groups": groups,
            "tables_searched": searched, "total_matches": total, "truncated": truncated,
        }

    async def execute_confirmed(
        self, confirmation_id: str, edited_sql: Optional[str] = None
    ) -> DBAgentState:
        """
        Execute a previously confirmed DML/DDL operation.

        Called after the user approves the operation in the UI.

        Args:
            confirmation_id: The confirmation ID from the pending operation.
            edited_sql: Optional edited SQL (if user modified the generated query).

        Returns:
            DBAgentState with execution results.
        """
        pending = get_pending(confirmation_id)
        if not pending:
            state = DBAgentState(question="", connection_ids=[])
            state.error = "Confirmation expired or not found. Please regenerate the query."
            return state

        state = pending.state

        # Use edited SQL if provided
        if edited_sql:
            state.generated_sql = edited_sql
            # Re-validate the edited SQL
            state = await validate_sql(state)
            if not state.sql_valid:
                return state

        # Execute the write operation
        state = await execute_sql(state, self.conn_manager, read_only=False)

        # Clean up the pending confirmation
        remove_pending(confirmation_id)

        if not state.error:
            state = await format_results(state)

        return state

    async def execute_direct(
        self, sql: str, connection_ids: list[str], session_id: Optional[str] = None
    ) -> DBAgentState:
        """Execute a user-confirmed write straight from client-provided SQL.

        Used when the in-memory pending confirmation is gone (server reload, TTL,
        different worker). The SQL is re-classified and re-validated (safety
        analysis + sanitizer) before running — confirmation already happened in
        the UI, so this runs the write without re-prompting.
        """
        state = DBAgentState(
            question="(confirmed operation)", connection_ids=connection_ids, session_id=session_id,
        )
        state.generated_sql = (sql or "").strip()
        if not state.generated_sql:
            state.error = "No SQL provided to execute."
            return state
        if not connection_ids:
            state.error = "No connection selected for the confirmed operation."
            return state

        # Re-detect intent from the SQL so validation runs in write mode.
        state.intent = await IntentDetector().detect(state.generated_sql)
        state = await validate_sql(state)
        if not state.sql_valid:
            return state

        state = await execute_sql(state, self.conn_manager, read_only=False)
        if not state.error:
            state = await format_results(state)
            _save_turn(state)
        return state

    async def run_stream(
        self, question: str, connection_ids: list[str], session_id: Optional[str] = None,
        user_intent: Optional[str] = None,
    ) -> AsyncIterator[dict]:
        """
        Streaming version: yields SSE events as the agent works.

        Event types:
          {"type": "thinking", "data": {...}}           — step updates
          {"type": "intent", "data": {...}}              — detected intent
          {"type": "sql", "data": "SELECT ..."}         — generated SQL
          {"type": "results", "data": {...}}            — query results (columns + rows)
          {"type": "safety_analysis", "data": {...}}    — impact analysis
          {"type": "confirmation_required", "data": {...}} — pauses for approval
          {"type": "text", "data": "..."}               — answer text chunks
          {"type": "done", "data": {...}}               — completion metadata
          {"type": "error", "data": "..."}              — error message
          {"type": "clarification_needed", "data": "..."} — agent asks user
        """
        state = DBAgentState(question=question, connection_ids=connection_ids, session_id=session_id,
                             user_intent=user_intent)
        start_time = time.perf_counter()

        # Conversational short-circuit: greetings / thanks / help need no SQL.
        if _answer_smalltalk(state):
            for step in state.thinking_steps:
                yield {"type": "thinking", "data": step}
            _save_turn(state)
            yield {"type": "text", "data": state.answer}
            yield {"type": "done", "data": {
                "total_ms": round((time.perf_counter() - start_time) * 1000, 1),
                "execution_ms": 0.0,
                "retries": 0,
                "sql": "",
                "intent": "READ",
                "operation": "NONE",
            }}
            return

        # Step 1: Detect intent
        state = await detect_intent(state)
        for step in state.thinking_steps:
            yield {"type": "thinking", "data": step}

        # Yield intent event for UI
        if state.intent:
            yield {
                "type": "intent",
                "data": {
                    "intent": state.intent.intent.value,
                    "operation": state.intent.operation,
                    "risk_level": state.intent.risk_level,
                    "summary": state.intent.summary,
                    "requires_confirmation": state.intent.requires_confirmation,
                },
            }

        # F5: cross-table value locator — "which table contains X" searches the DATA,
        # not the schema. Route it before NL2SQL so we never ask the LLM to guess where
        # a value lives.
        locate_val = detect_locate_intent(question)
        if locate_val:
            yield {"type": "thinking", "data": {
                "agent": "locator", "step": f"Searching every table for “{locate_val}”…", "icon": "🔎"}}
            result = await self.locate_value(locate_val, connection_ids, mode="exact")
            if not result["groups"]:
                # Nothing exact — retry as a substring search before giving up.
                yield {"type": "thinking", "data": {
                    "agent": "locator", "step": "No exact match — trying a contains search…", "icon": "🔎"}}
                result = await self.locate_value(locate_val, connection_ids, mode="contains")
            yield {"type": "locate", "data": result}
            state.answer = _format_locate_answer(result)
            yield {"type": "text", "data": state.answer}
            yield {"type": "done", "data": {
                "total_ms": round((time.perf_counter() - start_time) * 1000, 1),
                "execution_ms": 0.0, "retries": 0, "sql": "",
                "intent": "READ", "operation": "LOCATE",
            }}
            return

        # Step 2: Analyze schema
        state = await analyze_schema(state, self.conn_manager)
        for step in state.thinking_steps[-len(state.schemas) - 1:]:
            yield {"type": "thinking", "data": step}

        if not state.schemas:
            yield {"type": "error", "data": "No schemas loaded — check your connections"}
            return

        # Route: general (non-database) questions are answered conversationally.
        prev_steps = len(state.thinking_steps)
        if await classify_scope(state) == "general":
            state = await answer_general(state)
            for step in state.thinking_steps[prev_steps:]:
                yield {"type": "thinking", "data": step}
            if state.error:
                yield {"type": "error", "data": state.error}
                return
            _save_turn(state)
            yield {"type": "text", "data": state.answer}
            yield {"type": "done", "data": {
                "total_ms": round((time.perf_counter() - start_time) * 1000, 1),
                "execution_ms": 0.0,
                "retries": 0,
                "sql": "",
                "intent": "GENERAL",
                "operation": "NONE",
            }}
            return

        # Short-circuit: answer table-metadata questions from the loaded schema.
        prev_steps = len(state.thinking_steps)
        if _answer_metadata_question(state):
            for step in state.thinking_steps[prev_steps:]:
                yield {"type": "thinking", "data": step}
            yield {"type": "sql", "data": state.generated_sql}
            if state.results:
                yield {"type": "results", "data": state.results}
            _save_turn(state)
            yield {"type": "text", "data": state.answer}
            total_ms = (time.perf_counter() - start_time) * 1000
            yield {"type": "done", "data": {
                "total_ms": round(total_ms, 1),
                "execution_ms": 0.0,
                "retries": 0,
                "sql": state.generated_sql,
                "intent": state.intent.intent.value if state.intent else "READ",
                "operation": state.intent.operation if state.intent else "SELECT",
            }}
            return

        is_write = bool(state.intent and state.intent.is_write)

        if is_write:
            # ── Write path: single statement → validate → confirmation gate ──
            for attempt in range(state.max_retries + 1):
                state.retry_count = attempt
                prev_steps = len(state.thinking_steps)
                await generate_sql(state)
                for step in state.thinking_steps[prev_steps:]:
                    yield {"type": "thinking", "data": step}
                if state.error:
                    yield {"type": "error", "data": state.error}
                    return
                yield {"type": "sql", "data": state.generated_sql}

                prev_steps = len(state.thinking_steps)
                await validate_sql(state)
                for step in state.thinking_steps[prev_steps:]:
                    yield {"type": "thinking", "data": step}
                if not state.sql_valid:
                    if attempt < state.max_retries:
                        yield {"type": "thinking", "data": {
                            "agent": "agent", "step": f"Retrying (attempt {attempt + 2})...", "icon": "🔄"}}
                        continue
                    yield {"type": "clarification_needed", "data": (
                        f"I couldn't generate a valid SQL query after {state.max_retries + 1} attempts. "
                        f"Last error: {state.validation_error}\n\nCould you rephrase your question?")}
                    return

                # Confirmation gate — pause unless autonomy says otherwise.
                if _confirmation_required(state.intent, state.safety_analysis):
                    confirmation_id = _create_pending(state)
                    state.add_step("confirmation", "Waiting for your confirmation before executing", "⏸️")
                    yield {"type": "thinking", "data": state.thinking_steps[-1]}
                    if state.safety_analysis:
                        yield {"type": "safety_analysis", "data": _safety_payload(state.safety_analysis)}
                    yield {"type": "confirmation_required", "data": {
                        "confirmation_id": confirmation_id,
                        "sql": state.generated_sql,
                        "operation": state.intent.operation,
                        "risk_level": state.intent.risk_level,
                        "summary": state.intent.summary,
                        "requires_typed_confirmation": _needs_typed_confirmation(
                            state.intent, state.safety_analysis),
                    }}
                    yield {"type": "done", "data": {
                        "total_ms": round((time.perf_counter() - start_time) * 1000, 1),
                        "execution_ms": 0.0, "retries": state.retry_count,
                        "sql": state.generated_sql, "intent": state.intent.intent.value,
                        "operation": state.intent.operation}}
                    return

                prev_steps = len(state.thinking_steps)
                await execute_sql(state, self.conn_manager, read_only=False)
                for step in state.thinking_steps[prev_steps:]:
                    yield {"type": "thinking", "data": step}
                if state.error and "Execution failed" in state.error:
                    if attempt < state.max_retries:
                        state.validation_error = state.error
                        state.error = None
                        yield {"type": "thinking", "data": {
                            "agent": "agent", "step": f"Retrying after execution error (attempt {attempt + 2})...", "icon": "🔄"}}
                        continue
                    yield {"type": "error", "data": state.error}
                    return
                break
            if state.results:
                yield {"type": "results", "data": state.results}
        else:
            # ── Multi-step read path: chain queries until the answer is complete ──
            max_steps = max(1, getattr(get_settings(), "db_agent_max_steps", 6))
            for step_idx in range(max_steps):
                state.steps_taken = step_idx + 1
                state.validation_error = ""
                if max_steps > 1 and step_idx > 0:
                    yield {"type": "thinking", "data": {
                        "agent": "agent", "step": f"Step {step_idx + 1}: gathering more data...", "icon": "🧩"}}
                prev_steps = len(state.thinking_steps)
                ok = await _read_step(state, self.conn_manager)
                for s in state.thinking_steps[prev_steps:]:
                    yield {"type": "thinking", "data": s}
                if not ok:
                    yield {"type": "error", "data": state.error or "Query failed"}
                    return
                yield {"type": "sql", "data": state.generated_sql}
                if state.results:
                    yield {"type": "results", "data": state.results}
                state.step_results.append({
                    "sql": state.generated_sql,
                    "summary": _summarize_results(state.results),
                    "results": state.results,
                })
                if step_idx + 1 >= max_steps:
                    break
                if not await _need_more_steps(state):
                    break

        # ── Trust layer: verify the read BEFORE we synthesize the answer ──
        # Runs independent verification queries (reconciliation / orphan-row /
        # completeness) and streams a verdict the UI shows as the answer's headline.
        if not is_write and state.results:
            yield {"type": "thinking", "data": {
                "agent": "trust", "step": "Verifying the answer before you act on it…", "icon": "🛡️"}}
            try:
                from app.database_comm.trust import build_trust_report
                report = await build_trust_report(state, self.conn_manager)
            except Exception as e:
                logger.debug(f"trust report skipped: {e}")
                report = None
            if report:
                state.trust_report = report
                yield {"type": "trust", "data": report}

        # Synthesize the final answer
        prev_steps = len(state.thinking_steps)
        state = await format_results(state)
        for step in state.thinking_steps[prev_steps:]:
            yield {"type": "thinking", "data": step}

        # F4: stream the dynamic chart spec (separate event — the results event was
        # already emitted inside the read loop above). The frontend renders Chart/Table.
        if state.results and state.results.get("chart"):
            yield {"type": "chart", "data": state.results["chart"]}

        _save_turn(state)
        if state.answer:
            yield {"type": "text", "data": state.answer}

        total_ms = (time.perf_counter() - start_time) * 1000
        yield {"type": "done", "data": {
            "total_ms": round(total_ms, 1),
            "execution_ms": round(state.execution_time_ms, 1),
            "retries": state.retry_count,
            "sql": state.generated_sql,
            "intent": state.intent.intent.value if state.intent else "READ",
            "operation": state.intent.operation if state.intent else "SELECT",
        }}
