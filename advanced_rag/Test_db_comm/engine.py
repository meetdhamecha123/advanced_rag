"""
nl2sql/engine.py
================
Master NL->SQL engine for MySQL, driven by Amazon Bedrock DeepSeek-R1.

Design goals (and the specific failures each one fixes):

  * ChatBedrockConverse + model_id            -> fixes "model vs model_id" ambiguity and the
                                                 "model_kwargs structure differs" problem (Converse
                                                 takes temperature/max_tokens directly).
  * Defensive imports for every version-volatile symbol
                                              -> fixes add_messages / checkpointer / Command import drift.
  * Plain TypedDict state, NO message reducer in the hot path
                                              -> removes the TypedDict + add_messages version coupling.
  * interrupt() + checkpointer + Command(resume=...)
                                              -> the confirmation phase resumes the graph *after* the
                                                 schema and NL2SQL nodes have already run, so confirming
                                                 NEVER re-fetches the schema or re-runs NL2SQL.
  * Deterministic SQL classification with sqlparse (we never trust the LLM to decide DQL vs write).
  * Robust SQL extraction that strips DeepSeek-R1 <think> reasoning blocks.
  * Dependency injection of the LLM and DB engine so the whole thing is unit-testable without
    a live AWS account or MySQL server.

Public API:
    engine = NL2SQLEngine(db_url=..., region_name=..., model_id=...)
    result = engine.process("show me the 5 newest customers")          # DQL -> runs immediately
    result = engine.process("delete inactive users")                   # write -> awaiting_confirmation
    result = engine.confirm(result["thread_id"], approve=True)         # resume + execute
    result = engine.confirm(result["thread_id"], approve=False)        # resume + cancel
"""
from __future__ import annotations

import os
import re
import time
import uuid
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, TypedDict

import sqlparse
from sqlparse.sql import Statement

# --------------------------------------------------------------------------------------
# Version-defensive imports (these paths have moved between releases)
# --------------------------------------------------------------------------------------
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt, Command

try:  # newer name
    from langgraph.checkpoint.memory import InMemorySaver as _MemorySaver
except ImportError:  # pragma: no cover - older releases
    from langgraph.checkpoint.memory import MemorySaver as _MemorySaver

# add_messages is intentionally NOT used by the core state (see module docstring),
# but we resolve it defensively so callers who want chat history get a stable symbol.
try:  # pragma: no cover - exercised implicitly
    from langgraph.graph.message import add_messages  # noqa: F401
except ImportError:  # pragma: no cover
    try:
        from langgraph.graph import add_messages  # noqa: F401
    except ImportError:
        add_messages = None  # type: ignore

logger = logging.getLogger("nl2sql")

# --------------------------------------------------------------------------------------
# Operation taxonomy
# --------------------------------------------------------------------------------------
DQL_KEYWORDS = {"SELECT", "SHOW", "DESCRIBE", "DESC", "EXPLAIN", "WITH", "VALUES", "TABLE", "PRAGMA"}
DML_KEYWORDS = {"INSERT", "UPDATE", "DELETE", "REPLACE", "MERGE", "LOAD", "CALL",
                "EXEC", "EXECUTE", "COPY", "UPSERT"}
DDL_KEYWORDS = {"CREATE", "ALTER", "DROP", "TRUNCATE", "RENAME", "VACUUM", "ANALYZE", "REINDEX", "COMMENT"}
DCL_KEYWORDS = {"GRANT", "REVOKE", "DENY"}
TCL_KEYWORDS = {"COMMIT", "ROLLBACK", "SAVEPOINT", "START", "BEGIN", "SET", "USE"}


def classify_sql(sql: str) -> str:
    """
    Deterministically classify a single SQL statement using sqlparse.
    Returns one of: 'DQL', 'DML', 'DDL', 'DCL', 'TCL', 'UNKNOWN', 'EMPTY', 'MULTI'.

    'MULTI' is returned when more than one executable statement is present; we treat
    that as unsafe-by-default so the LLM cannot smuggle a write behind a read.
    """
    if not sql or not sql.strip():
        return "EMPTY"

    statements = [s for s in sqlparse.parse(sql) if str(s).strip().rstrip(";").strip()]
    if len(statements) > 1:
        return "MULTI"
    if not statements:
        return "EMPTY"

    stmt: Statement = statements[0]
    # CTE special case: WITH ... SELECT is read-only; WITH ... DELETE/UPDATE is a write.
    first_kw = _first_keyword(stmt)
    if first_kw == "WITH":
        body = str(stmt).upper()
        if any(re.search(rf"\)\s*{w}\b", body) for w in ("INSERT", "UPDATE", "DELETE")):
            return "DML"
        return "DQL"

    if first_kw in DQL_KEYWORDS:
        return "DQL"
    if first_kw in DML_KEYWORDS:
        return "DML"
    if first_kw in DDL_KEYWORDS:
        return "DDL"
    if first_kw in DCL_KEYWORDS:
        return "DCL"
    if first_kw in TCL_KEYWORDS:
        return "TCL"
    return "UNKNOWN"


def _first_keyword(stmt: Statement) -> str:
    for token in stmt.tokens:
        if token.is_whitespace:
            continue
        if token.ttype in (sqlparse.tokens.Keyword, sqlparse.tokens.Keyword.DDL,
                            sqlparse.tokens.Keyword.DML, sqlparse.tokens.Keyword.CTE):
            return token.value.upper()
        # sqlparse sometimes wraps the leading word differently
        val = str(token).strip().split()[0].upper() if str(token).strip() else ""
        if val:
            return val
    return ""


def requires_confirmation(operation: str) -> bool:
    """DQL runs immediately; everything that mutates or is ambiguous needs human approval."""
    return operation != "DQL"


# How many times the engine may auto-fix a failing READ query before giving up.
MAX_SQL_RETRIES = 1


# --------------------------------------------------------------------------------------
# SQL extraction from (possibly reasoning-heavy) LLM output
# --------------------------------------------------------------------------------------
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"```(?:sql)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)
_LEADING_SQL_RE = re.compile(
    r"\b(WITH|SELECT|SHOW|DESCRIBE|DESC|EXPLAIN|INSERT|UPDATE|DELETE|REPLACE|"
    r"CREATE|ALTER|DROP|TRUNCATE|RENAME|GRANT|REVOKE|CALL)\b",
    re.IGNORECASE,
)


def extract_sql(raw: str) -> str:
    """
    Pull a single clean SQL statement out of raw model output.
    Handles DeepSeek-R1 <think>...</think> reasoning, ```sql fences, and bare statements.
    """
    if not raw:
        return ""
    text = _THINK_RE.sub("", raw).strip()

    fences = _FENCE_RE.findall(text)
    if fences:
        candidate = fences[-1].strip()  # last fenced block = the final answer
    else:
        m = _LEADING_SQL_RE.search(text)
        candidate = text[m.start():].strip() if m else text.strip()

    # Normalise whitespace/trailing semicolon ONLY. We deliberately do NOT collapse to the
    # first statement: if the model emits multiple statements (e.g. an injected DROP behind a
    # SELECT), the classifier must see them and reject as MULTI rather than silently truncating.
    return candidate.strip().rstrip(";").strip()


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


_LOCATE_RE = re.compile(
    r"\b(which tables?|what tables?|in which table|where (?:is|are|does|do|can i find)|"
    r"find (?:the )?table|locate)\b",
    re.IGNORECASE,
)


def detect_locate_intent(question: str):
    """
    If the question is asking 'which table contains value X / where is X', return the value
    to locate; otherwise None. Conservative: needs a locate phrase AND an extractable value
    (quoted text preferred) so normal questions are never hijacked.
    """
    if not question or not _LOCATE_RE.search(question):
        return None
    m = re.search(r"[\"'‘’“”]([^\"'‘’“”]+)", question)
    if m:
        return m.group(1).strip()
    m = re.search(r"(?:contains?|holds?|has|value|equal to|=)\s+(.+)$", question, re.IGNORECASE)
    if m:
        val = m.group(1).strip().rstrip("?.! ").strip()
        val = re.sub(r"\s+(?:in|across|the|all|whole|entire|database|tables?|records?)\b.*$",
                     "", val, flags=re.IGNORECASE).strip()
        return val or None
    return None


def _parse_suggestions(raw: str, n: int) -> list:
    """Parse a JSON array of suggestion strings from model output; fall back to bullet lines."""
    import json
    if not raw:
        return []
    text = _THINK_RE.sub("", raw).strip()
    start, end = text.find("["), text.rfind("]")
    if start != -1 and end > start:
        try:
            arr = json.loads(text[start:end + 1])
            out = []
            for x in arr:
                if isinstance(x, str) and x.strip():
                    out.append(x.strip())
                elif isinstance(x, dict) and x.get("question"):
                    out.append(str(x["question"]).strip())
            if out:
                return out[:n]
        except Exception:
            pass
    # Fallback: strip list markers from lines.
    lines = [re.sub(r'^[\s\-*0-9.)"]+', "", ln).strip().strip('"')
             for ln in text.splitlines() if ln.strip()]
    return [ln for ln in lines if len(ln) > 8][:n]


def _parse_panel_specs(raw: str, max_panels: int) -> list:
    """
    Pull a JSON array of {title, sql} dashboard panel specs out of raw model output
    (handles <think> blocks and surrounding prose). Returns a cleaned, de-duped list.
    """
    import json
    if not raw:
        return []
    text = _THINK_RE.sub("", raw).strip()
    # Grab the outermost [...] block.
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end == -1 or end <= start:
        return []
    try:
        items = json.loads(text[start:end + 1])
    except Exception:
        return []
    out, seen = [], set()
    for it in items:
        if not isinstance(it, dict):
            continue
        sql = (it.get("sql") or "").strip().rstrip(";").strip()
        title = (it.get("title") or "").strip() or "Untitled"
        if not sql or sql.lower() in seen:
            continue
        seen.add(sql.lower())
        out.append({"title": title, "sql": sql})
        if len(out) >= max_panels:
            break
    return out


# --------------------------------------------------------------------------------------
# Schema introspection with TTL cache (so confirmation / repeat calls don't re-reflect)
# --------------------------------------------------------------------------------------
@dataclass
class SchemaCache:
    ttl_seconds: int = 300
    _value: Optional[str] = field(default=None, repr=False)
    _ts: float = 0.0

    def get(self, loader: Callable[[], str]) -> str:
        now = time.time()
        if self._value is not None and (now - self._ts) < self.ttl_seconds:
            return self._value
        self._value = loader()
        self._ts = now
        return self._value

    def invalidate(self) -> None:
        self._value = None
        self._ts = 0.0


def reflect_schema(db_engine, schema: Optional[str] = None) -> str:
    """
    Produce a compact CREATE-TABLE-style schema description for the prompt.
    Dialect-agnostic: uses SQLAlchemy's inspector, so it works for MySQL, PostgreSQL,
    SQL Server, and SQLite alike. `schema` optionally restricts to a named schema/namespace
    (e.g. 'public' on Postgres, 'dbo' on MSSQL).
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(db_engine)
    lines: list[str] = []
    table_names = inspector.get_table_names(schema=schema)
    try:
        view_names = inspector.get_view_names(schema=schema)
    except Exception:
        view_names = []

    for table in table_names:
        cols = inspector.get_columns(table, schema=schema)
        col_defs = [f"  {c['name']} {c['type']}" for c in cols]
        try:
            pk = inspector.get_pk_constraint(table, schema=schema).get("constrained_columns") or []
        except Exception:
            pk = []
        if pk:
            col_defs.append(f"  PRIMARY KEY ({', '.join(pk)})")
        try:
            fks = inspector.get_foreign_keys(table, schema=schema)
        except Exception:
            fks = []
        for fk in fks:
            ref = fk.get("referred_table")
            local = ", ".join(fk.get("constrained_columns") or [])
            remote = ", ".join(fk.get("referred_columns") or [])
            if ref and local:
                col_defs.append(f"  FOREIGN KEY ({local}) REFERENCES {ref}({remote})")
        lines.append(f"TABLE {table} (\n" + ",\n".join(col_defs) + "\n);")

    for view in view_names:
        lines.append(f"VIEW {view} (...)  -- read-only view")

    return "\n\n".join(lines) if lines else "-- (no tables found)"


# Backward-compatible alias (the original name).
reflect_mysql_schema = reflect_schema


def introspect_schema(db_engine, schema: Optional[str] = None) -> dict:
    """
    Structured schema introspection for the Schema Browser UI. Returns:

        {"tables": [{"name", "type", "columns": [...], "foreign_keys": [...]}, ...],
         "views":  [...]}

    where each column is {name, type, nullable, primary_key, foreign_key} and foreign_key
    is None or {"ref_table", "ref_column"}. Dialect-agnostic (SQLAlchemy inspector).
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(db_engine)

    def describe(table: str) -> tuple[list, list]:
        cols = inspector.get_columns(table, schema=schema)
        try:
            pk = set(inspector.get_pk_constraint(table, schema=schema).get("constrained_columns") or [])
        except Exception:
            pk = set()
        try:
            fks = inspector.get_foreign_keys(table, schema=schema)
        except Exception:
            fks = []
        # Map a local column -> its FK target, so we can flag it in the tree.
        fk_by_col: dict[str, dict] = {}
        for fk in fks:
            local = fk.get("constrained_columns") or []
            remote = fk.get("referred_columns") or []
            for i, lc in enumerate(local):
                fk_by_col[lc] = {
                    "ref_table": fk.get("referred_table"),
                    "ref_column": remote[i] if i < len(remote) else None,
                }
        out_cols = [{
            "name": c["name"],
            "type": str(c["type"]),
            "nullable": bool(c.get("nullable", True)),
            "primary_key": c["name"] in pk,
            "foreign_key": fk_by_col.get(c["name"]),
        } for c in cols]
        fk_list = [{
            "columns": fk.get("constrained_columns") or [],
            "ref_table": fk.get("referred_table"),
            "ref_columns": fk.get("referred_columns") or [],
        } for fk in fks]
        return out_cols, fk_list

    tables = []
    for t in inspector.get_table_names(schema=schema):
        cols, fks = describe(t)
        tables.append({"name": t, "type": "table", "columns": cols, "foreign_keys": fks})

    views = []
    try:
        view_names = inspector.get_view_names(schema=schema)
    except Exception:
        view_names = []
    for v in view_names:
        try:
            cols, _ = describe(v)
        except Exception:
            cols = []
        views.append({"name": v, "type": "view", "columns": cols, "foreign_keys": []})

    return {"tables": tables, "views": views}


# --------------------------------------------------------------------------------------
# The master prompt (dialect-aware)
# --------------------------------------------------------------------------------------
DIALECT_HINTS = {
    "mysql": (
        "Quote identifiers with backticks `like_this` only when needed. "
        "Limit rows with `LIMIT n` (or `LIMIT offset, n`). Use STR_TO_DATE/DATE_ADD for dates."
    ),
    "postgresql": (
        'Quote identifiers with double quotes "like_this" only when needed. '
        "Limit rows with `LIMIT n OFFSET m`. Use ILIKE for case-insensitive match; "
        "use to_char/date_trunc/INTERVAL for dates; string concat with || ."
    ),
    "mssql": (
        "Quote identifiers with square brackets [like_this]. There is NO LIMIT clause: use "
        "`SELECT TOP (n) ...`, or `ORDER BY ... OFFSET m ROWS FETCH NEXT n ROWS ONLY`. "
        "Use GETDATE()/DATEADD/DATEDIFF for dates; string concat with + ."
    ),
    "sqlite": (
        'Quote identifiers with double quotes "like_this" only when needed. '
        "Limit rows with `LIMIT n OFFSET m`. Date functions: date()/strftime(). "
        "Note SQLite has dynamic typing."
    ),
}

MASTER_SYSTEM_PROMPT_TEMPLATE = """\
You are a world-class SQL engineer for {dialect} embedded in a database tool. You translate a
user's natural-language request into ONE syntactically valid {dialect} statement.

ABSOLUTE RULES
1. Use ONLY tables and columns that appear in the provided SCHEMA. Never invent names.
2. Produce exactly ONE statement. Never stack multiple statements with semicolons.
3. Write idiomatic {dialect}. {dialect_hints}
4. For read requests, return a query (SELECT/SHOW/DESCRIBE/EXPLAIN as appropriate) that fully
   answers the question.
5. For changes (INSERT/UPDATE/DELETE/CREATE/ALTER/DROP/...), write the precise statement the
   user asked for. Do NOT add safety row limits to writes unless the user asked. Do NOT soften
   a DELETE into a SELECT. The tool layer handles human confirmation; your job is correctness.
6. If the request is ambiguous, choose the most reasonable interpretation and proceed.
7. Handle arbitrary complexity: joins, subqueries, CTEs, window functions, aggregation,
   grouping, having, unions, date math, etc.
8. If a CONVERSATION CONTEXT section is present, use it to resolve follow-up references in the
   current request (e.g. "those", "that table", "the same customer", "now sort them by date").
   The CURRENT user request is what you must answer; prior turns are only context.
9. If a BUSINESS GLOSSARY section is present, apply those definitions when the user's terms
   match (e.g. expand "MRR" to its defined SQL expression/filter). Translate the business
   term into the correct SQL using the provided definition.

OUTPUT FORMAT
Think privately if you must, but your FINAL answer MUST be a single fenced SQL block:

```sql
<your single {dialect} statement here>
```

Output nothing after the closing fence.
"""


def build_system_prompt(dialect: str) -> str:
    """Render the master prompt for a specific backend dialect."""
    d = (dialect or "sql").lower()
    pretty = {"mysql": "MySQL", "postgresql": "PostgreSQL",
              "mssql": "Microsoft SQL Server (T-SQL)", "sqlite": "SQLite"}.get(d, dialect)
    return MASTER_SYSTEM_PROMPT_TEMPLATE.format(
        dialect=pretty, dialect_hints=DIALECT_HINTS.get(d, "Write standard, portable SQL.")
    )


# Backward-compatible export: the generic (MySQL) rendering.
MASTER_SYSTEM_PROMPT = build_system_prompt("mysql")

USER_PROMPT_TEMPLATE = """\
SCHEMA
------
{schema}
{conversation_context}{glossary}
USER REQUEST
------------
{question}

Return one SQL statement in a ```sql block.
"""


def format_glossary(glossary: Optional[list], question: str) -> str:
    """
    Render the BUSINESS GLOSSARY block with only the terms that appear in the current
    question (keeps the prompt lean). Each item is {"term", "definition"}. Returns "" if
    nothing matches, so first/unrelated questions stay clean.
    """
    if not glossary:
        return ""
    q = (question or "").lower()
    matched = []
    for item in glossary:
        term = (item.get("term") or "").strip()
        definition = (item.get("definition") or "").strip()
        if not term or not definition:
            continue
        # word-ish boundary match so "MRR" doesn't match inside another word
        if re.search(r"(?<![a-z0-9])" + re.escape(term.lower()) + r"(?![a-z0-9])", q):
            matched.append((term, definition))
    if not matched:
        return ""
    body = "\n".join(f'- "{t}" means: {d}' for t, d in matched)
    return (
        "\nBUSINESS GLOSSARY (apply these definitions when the user's terms match)\n"
        "----------------------------------------------------------------------\n"
        f"{body}\n"
    )


def format_conversation_context(history: Optional[list], max_turns: int = 5) -> str:
    """
    Render the last `max_turns` Q+SQL+answer turns as a compact "CONVERSATION CONTEXT"
    block so the model can resolve follow-ups ("those", "that table", "the same customer").
    Returns "" when there is no history, so the prompt stays clean for first questions.
    """
    if not history:
        return ""
    recent = history[-max_turns:]
    lines: list[str] = []
    for i, turn in enumerate(recent, start=1):
        q = (turn.get("question") or "").strip()
        sql = (turn.get("sql") or "").strip()
        ans = (turn.get("answer") or "").strip()
        if len(ans) > 300:  # answers can be long; keep the prompt lean
            ans = ans[:300].rstrip() + "…"
        block = f"Turn {i}:\n  User: {q}"
        if sql:
            block += f"\n  SQL: {sql}"
        if ans:
            block += f"\n  Answer: {ans}"
        lines.append(block)
    body = "\n".join(lines)
    return (
        "\nCONVERSATION CONTEXT (recent turns - use to resolve follow-up references)\n"
        "-----------------------------------------------------------------------\n"
        f"{body}\n"
    )


# --------------------------------------------------------------------------------------
# Bedrock DeepSeek LLM factory
# --------------------------------------------------------------------------------------
def build_bedrock_llm(
    model_id: str = "us.deepseek.r1-v1:0",
    region_name: str = "us-east-1",
    temperature: float = 0.0,
    max_tokens: int = 2048,
):
    """
    Build a ChatBedrockConverse client for DeepSeek-R1.

    We use ChatBedrockConverse (the standardized Bedrock Converse API) rather than ChatBedrock:
      * the parameter is `model_id` (verified current),
      * temperature/max_tokens are passed directly (no version-fragile model_kwargs dict),
      * DeepSeek-R1 supports the Converse API.

    `model_id` defaults to the cross-region inference profile `us.deepseek.r1-v1:0`.
    Use the regional id `deepseek.r1-v1:0` if you are pinned to a single region.
    """
    from langchain_aws import ChatBedrockConverse  # imported lazily so tests don't need boto3

    return ChatBedrockConverse(
        model_id=model_id,
        region_name=region_name,
        temperature=temperature,
        max_tokens=max_tokens,
    )


def preflight_bedrock_access(model_id: str = "us.deepseek.r1-v1:0", region_name: str = "us-east-1") -> dict:
    """
    Verify the account actually has access to the DeepSeek model BEFORE the first real query,
    so we fail with an actionable message instead of a cryptic AccessDenied mid-flow.
    """
    try:
        import boto3
        from botocore.exceptions import ClientError
    except Exception as exc:  # pragma: no cover
        return {"ok": False, "reason": f"boto3 not installed: {exc}"}

    client = boto3.client("bedrock-runtime", region_name=region_name)
    try:
        client.converse(
            modelId=model_id,
            messages=[{"role": "user", "content": [{"text": "ping"}]}],
            inferenceConfig={"maxTokens": 8},
        )
        return {"ok": True, "model_id": model_id, "region": region_name}
    except ClientError as exc:  # pragma: no cover - needs live AWS
        code = exc.response.get("Error", {}).get("Code", "")
        if code in ("AccessDeniedException", "ValidationException"):
            return {
                "ok": False,
                "reason": (
                    f"Bedrock denied access to '{model_id}' in {region_name}. "
                    "Enable it in the AWS Console: Bedrock -> Model access -> request access "
                    "to DeepSeek-R1, and confirm the model id/region. Cross-region profile is "
                    "'us.deepseek.r1-v1:0'; regional id is 'deepseek.r1-v1:0'."
                ),
                "error_code": code,
            }
        return {"ok": False, "reason": str(exc), "error_code": code}


# --------------------------------------------------------------------------------------
# Graph state
# --------------------------------------------------------------------------------------
class AgentState(TypedDict, total=False):
    question: str
    conversation_history: list  # prior [{question, sql, answer}, ...] turns for follow-ups
    glossary: list              # [{term, definition}, ...] business definitions to inject
    schema: str
    sql: str
    operation: str          # DQL / DML / DDL / ...
    needs_confirmation: bool
    decision: str           # 'approve' / 'cancel'  (set by the interrupt resume)
    status: str             # completed / awaiting_confirmation / cancelled / error
    rows: list[dict]
    rowcount: int
    answer: str
    chart: dict             # dynamic visualisation spec for the result (see charts.py)
    error: str
    exec_error: str         # last execution error (drives the self-heal retry loop)
    retry_count: int        # number of auto-fix attempts already made (capped)


# --------------------------------------------------------------------------------------
# Engine
# --------------------------------------------------------------------------------------
class NL2SQLEngine:
    def __init__(
        self,
        db_url: Optional[str] = None,
        db_engine: Any = None,
        llm: Any = None,
        model_id: str = "us.deepseek.r1-v1:0",
        region_name: str = "us-east-1",
        schema_ttl: int = 300,
        max_result_rows: int = 500,
        summarize: bool = True,
        db_schema: Optional[str] = None,
    ):
        if db_engine is None and db_url is None:
            raise ValueError("Provide either db_url or db_engine.")
        if db_engine is None:
            from connection import create_db_engine
            db_engine = create_db_engine(db_url)
        self.db = db_engine
        self.db_schema = db_schema
        # Backend dialect drives both prompt syntax and the (informational) classifier.
        try:
            self.dialect_name = db_engine.dialect.name  # 'mysql' / 'postgresql' / 'mssql' / 'sqlite'
        except Exception:
            self.dialect_name = "sql"
        self.system_prompt = build_system_prompt(self.dialect_name)
        self.llm = llm if llm is not None else build_bedrock_llm(model_id, region_name)
        self.schema_cache = SchemaCache(ttl_seconds=schema_ttl)
        self.struct_cache = SchemaCache(ttl_seconds=schema_ttl)  # cached structured schema (dict)
        self.max_result_rows = max_result_rows
        self.summarize = summarize
        # RAG schema linking: for big schemas, send only the top-K relevant tables.
        self.rag_threshold = 15   # table count above which RAG kicks in
        self.rag_top_k = 5
        self._linker = None
        self._suggestions = None  # cached starter-question suggestions for this DB
        self.checkpointer = _MemorySaver()
        self.graph = self._build_graph()

    # ---- connection factories -----------------------------------------------------
    @classmethod
    def from_url(cls, db_url, **kwargs) -> "NL2SQLEngine":
        """Connect via any SQLAlchemy URL string, e.g.
        'postgresql+psycopg2://user:pw@host:5432/db' or 'mssql+pyodbc://...'."""
        from connection import create_db_engine
        return cls(db_engine=create_db_engine(db_url), **kwargs)

    @classmethod
    def from_credentials(
        cls,
        dialect: str,
        *,
        host=None, port=None, username=None, password=None, database=None,
        driver=None, odbc_driver=None, query=None, db_schema=None, **kwargs,
    ) -> "NL2SQLEngine":
        """Connect to an online/server-side DB with plain credentials.

        dialect: 'mysql' | 'postgresql' | 'mssql' | 'sqlite' (aliases ok).
        """
        from connection import make_db_url, create_db_engine
        url = make_db_url(dialect, host=host, port=port, username=username,
                          password=password, database=database, driver=driver,
                          odbc_driver=odbc_driver, query=query)
        return cls(db_engine=create_db_engine(url), db_schema=db_schema, **kwargs)

    @classmethod
    def from_sqlite_file(cls, path: str, **kwargs) -> "NL2SQLEngine":
        """Open a local SQLite database file (.db / .sqlite / .sqlite3)."""
        from connection import engine_from_sqlite_file
        return cls(db_engine=engine_from_sqlite_file(path), **kwargs)

    @classmethod
    def from_sql_script(cls, path: str, *, target_url=None, strict: bool = False, **kwargs):
        """Load a .sql script/dump into a database (in-memory SQLite by default) and connect.

        Returns (engine, load_report). Inspect load_report.errors for any statements the
        target couldn't run (common when a dump is dialect-specific).
        """
        from connection import load_sql_script
        db_engine, report = load_sql_script(path, target_url=target_url, strict=strict)
        return cls(db_engine=db_engine, **kwargs), report

    @classmethod
    def open(cls, source: str, **kwargs) -> "NL2SQLEngine":
        """Smart opener for a single string:
          * a SQLAlchemy URL  -> from_url
          * a .db/.sqlite file -> from_sqlite_file
          * a .sql file        -> from_sql_script (returns engine only; use from_sql_script for the report)
        """
        from connection import looks_like_sqlite_file, looks_like_sql_script
        if "://" in source:
            return cls.from_url(source, **kwargs)
        if looks_like_sql_script(source):
            eng, _report = cls.from_sql_script(source, **kwargs)
            return eng
        if looks_like_sqlite_file(source):
            return cls.from_sqlite_file(source, **kwargs)
        raise ValueError(
            f"Cannot infer source type from {source!r}. Pass a SQLAlchemy URL, a .db/.sqlite "
            "file, or a .sql script."
        )

    # ---- schema -------------------------------------------------------------------
    def get_schema(self, force_refresh: bool = False) -> str:
        if force_refresh:
            self.schema_cache.invalidate()
        return self.schema_cache.get(lambda: reflect_schema(self.db, schema=self.db_schema))

    def get_schema_structured(self) -> dict:
        """Structured tables/columns/types/FKs for the Schema Browser (see introspect_schema)."""
        return self.struct_cache.get(lambda: introspect_schema(self.db, schema=self.db_schema))

    # ---- RAG schema linking -------------------------------------------------------
    def _format_structured_tables(self, tables: list) -> str:
        """Render a subset of structured tables as CREATE-TABLE-style text for the prompt."""
        lines = []
        for t in tables:
            col_defs = [f"  {c['name']} {c['type']}" for c in t.get("columns", [])]
            pk = [c["name"] for c in t.get("columns", []) if c.get("primary_key")]
            if pk:
                col_defs.append(f"  PRIMARY KEY ({', '.join(pk)})")
            for fk in t.get("foreign_keys", []):
                local = ", ".join(fk.get("columns") or [])
                ref = fk.get("ref_table")
                remote = ", ".join(fk.get("ref_columns") or [])
                if ref and local:
                    col_defs.append(f"  FOREIGN KEY ({local}) REFERENCES {ref}({remote})")
            lines.append(f"TABLE {t['name']} (\n" + ",\n".join(col_defs) + "\n);")
        return "\n\n".join(lines) if lines else "-- (no tables found)"

    def _ensure_linker(self, tables: list):
        if self._linker is None:
            from schema_linker import SchemaLinker
            self._linker = SchemaLinker(f"schema_{uuid.uuid4().hex[:8]}")
            self._linker.build(tables)
        return self._linker

    def schema_for_question(self, question: str) -> str:
        """
        Schema text to feed the NL2SQL prompt. Small DBs get the full schema; large DBs get
        only the top-K tables most relevant to the question (RAG schema linking), expanded by
        one foreign-key hop so joins still resolve. Falls back to full schema on any error.
        """
        try:
            info = self.get_schema_structured()
        except Exception as exc:  # pragma: no cover
            logger.warning("structured schema failed, using full reflect: %s", exc)
            return self.get_schema()
        tables = info.get("tables", [])
        if len(tables) <= self.rag_threshold:
            return self.get_schema()  # small schema: send it all (includes views)

        linker = self._ensure_linker(tables)
        names = set(linker.retrieve(question, self.rag_top_k))
        by_name = {t["name"]: t for t in tables}
        # Expand by one FK hop so referenced tables are available for joins.
        for n in list(names):
            for fk in by_name.get(n, {}).get("foreign_keys", []):
                rt = fk.get("ref_table")
                if rt in by_name:
                    names.add(rt)
        selected = [t for t in tables if t["name"] in names]
        header = (f"-- RAG schema linking: showing {len(selected)} of {len(tables)} tables "
                  f"most relevant to this question.\n")
        return header + self._format_structured_tables(selected)

    # ---- records relationship explorer (FK-driven tree of actual data) ------------
    def _structured_index(self) -> dict:
        """{table_name: table_dict} over tables AND views, for validation/lookup."""
        info = self.get_schema_structured()
        idx = {t["name"]: t for t in info["tables"]}
        idx.update({v["name"]: v for v in info["views"]})
        idx["__tables__"] = info["tables"]  # keep the ordered table list for FK scanning
        return idx

    def record_roots(self, table: str, limit: int = 25) -> dict:
        """Top rows of a table to seed the relationship tree. Read-only."""
        from sqlalchemy import text as sa_text
        idx = self._structured_index()
        if table not in idx:
            raise ValueError(f"Unknown table: {table!r}")
        quote = self.db.dialect.identifier_preparer.quote
        pk_cols = [c["name"] for c in idx[table]["columns"] if c.get("primary_key")]
        sql = f"SELECT * FROM {quote(table)} LIMIT {int(limit)}"
        with self.db.connect() as conn:
            res = conn.execute(sa_text(sql))
            rows = [dict(r) for r in res.mappings().fetchmany(int(limit))]
        return {"table": table, "pk_cols": pk_cols, "rows": rows}

    def record_children(self, table: str, pk_values: dict, limit: int = 25) -> list:
        """
        For a parent record (identified by pk_values), return child records from every table
        whose foreign key references `table`. Grouped per child table. Read-only, parameterized.
        """
        from sqlalchemy import text as sa_text
        idx = self._structured_index()
        if table not in idx:
            raise ValueError(f"Unknown table: {table!r}")
        quote = self.db.dialect.identifier_preparer.quote
        results = []
        with self.db.connect() as conn:
            for child in idx["__tables__"]:
                for fk in child.get("foreign_keys", []):
                    if fk.get("ref_table") != table:
                        continue
                    child_cols = fk.get("columns") or []
                    ref_cols = fk.get("ref_columns") or []
                    conds, params, ok = [], {}, True
                    for i, cc in enumerate(child_cols):
                        rc = ref_cols[i] if i < len(ref_cols) else None
                        if rc is None or rc not in pk_values:
                            ok = False
                            break
                        conds.append(f"{quote(cc)} = :p{i}")
                        params[f"p{i}"] = pk_values[rc]
                    if not ok or not conds:
                        continue
                    sql = (f"SELECT * FROM {quote(child['name'])} "
                           f"WHERE {' AND '.join(conds)} LIMIT {int(limit)}")
                    try:
                        res = conn.execute(sa_text(sql), params)
                        rows = [dict(r) for r in res.mappings().fetchmany(int(limit))]
                    except Exception as exc:  # pragma: no cover - surface empty group
                        logger.warning("record_children query failed for %s: %s", child["name"], exc)
                        rows = []
                    pk_cols = [c["name"] for c in child["columns"] if c.get("primary_key")]
                    results.append({
                        "child_table": child["name"],
                        "via": list(zip(child_cols, ref_cols)),
                        "pk_cols": pk_cols,
                        "rows": rows,
                    })
        return results

    # ---- LLM NL2SQL ---------------------------------------------------------------
    def _generate_sql(self, question: str, schema: str, history: Optional[list] = None,
                      glossary: Optional[list] = None) -> str:
        messages = [
            ("system", self.system_prompt),
            ("human", USER_PROMPT_TEMPLATE.format(
                schema=schema,
                conversation_context=format_conversation_context(history),
                glossary=format_glossary(glossary, question),
                question=question,
            )),
        ]
        resp = self.llm.invoke(messages)
        raw = resp.content if hasattr(resp, "content") else str(resp)
        if isinstance(raw, list):  # Converse may return content blocks
            raw = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in raw)
        return extract_sql(raw)

    def _fix_sql(self, question: str, schema: str, bad_sql: str, error: str) -> str:
        """
        Ask the LLM to repair a statement that failed to execute, given the exact DB error.
        Returns a cleaned single statement (the caller re-validates it before running).
        """
        fix_prompt = (
            f"You wrote SQL for {self.dialect_name} that FAILED to execute. Repair it so it "
            "runs correctly against the schema below. Keep the original intent of the request.\n\n"
            f"SCHEMA\n------\n{schema}\n\n"
            f"ORIGINAL REQUEST\n----------------\n{question}\n\n"
            f"FAILED SQL\n----------\n{bad_sql}\n\n"
            f"DATABASE ERROR\n--------------\n{error}\n\n"
            "Common causes: a column/table name not in the schema, a dialect-specific function "
            "or quoting issue, GROUP BY rules, or a missing JOIN condition. "
            "Return ONLY the corrected single statement in a ```sql block."
        )
        messages = [("system", self.system_prompt), ("human", fix_prompt)]
        resp = self.llm.invoke(messages)
        raw = resp.content if hasattr(resp, "content") else str(resp)
        if isinstance(raw, list):
            raw = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in raw)
        return extract_sql(raw)

    # ---- DB execution -------------------------------------------------------------
    def _execute(self, sql: str, operation: str) -> dict:
        from sqlalchemy import text as sa_text
        with self.db.begin() as conn:  # begin() = transactional; commits writes automatically
            result = conn.execute(sa_text(sql))
            if result.returns_rows:
                rows = [dict(r) for r in result.mappings().fetchmany(self.max_result_rows)]
                return {"rows": rows, "rowcount": len(rows)}
            return {"rows": [], "rowcount": result.rowcount}

    # ---- optional NL answer -------------------------------------------------------
    def _summarize(self, question: str, sql: str, operation: str, rows: list, rowcount: int) -> str:
        if not self.summarize:
            return ""
        if operation == "DQL":
            preview = rows[:20]
            prompt = (
                "Answer the user's question in 1-3 sentences using ONLY the query result. "
                "Be concrete and cite numbers.\n\n"
                f"Question: {question}\nSQL: {sql}\nRows (up to 20): {preview}"
            )
        else:
            prompt = (
                f"In one sentence, confirm what changed. Operation={operation}, "
                f"rows affected={rowcount}, SQL={sql}."
            )
        try:
            resp = self.llm.invoke([("human", prompt)])
            raw = resp.content if hasattr(resp, "content") else str(resp)
            if isinstance(raw, list):
                raw = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in raw)
            return _THINK_RE.sub("", raw).strip()
        except Exception as exc:  # pragma: no cover - summary is best-effort
            logger.warning("summary failed: %s", exc)
            return ""

    # ---- error-recovery: rephrase a failed/ambiguous question --------------------
    def rephrase_question(self, question: str) -> str:
        """
        Rewrite a question that failed or returned nothing into a clearer, more explicit
        natural-language query, grounded in the live schema. Best-effort: on any failure we
        return the original question so the retry button always has something to pre-fill.
        """
        try:
            schema = self.get_schema()
        except Exception:
            schema = ""
        prompt = (
            "A user's database question either failed or returned no useful result. "
            "Rewrite it as ONE clearer natural-language question that is more explicit about "
            "the tables, columns, and filters likely involved. Keep the user's intent. "
            "Use the schema to ground table/column names. "
            "Return ONLY the rewritten question text - no quotes, no preamble, no SQL.\n\n"
            f"SCHEMA\n------\n{schema}\n\n"
            f"ORIGINAL QUESTION\n-----------------\n{question}"
        )
        try:
            resp = self.llm.invoke([("human", prompt)])
            raw = resp.content if hasattr(resp, "content") else str(resp)
            if isinstance(raw, list):
                raw = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in raw)
            text = _THINK_RE.sub("", raw).strip().strip('"').strip()
            # Guard against the model echoing a multi-line essay; take the first sentence/line.
            first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
            return first_line or question
        except Exception as exc:  # pragma: no cover - best effort
            logger.warning("rephrase failed: %s", exc)
            return question

    # ---- query suggestions (schema-aware starter questions) -----------------------
    def suggest_questions(self, n: int = 8) -> list:
        """
        Generate diverse, useful natural-language questions tailored to THIS database's schema.
        Cached per connection (cleared when the schema changes). Best-effort: returns [] on error.
        """
        if self._suggestions:
            return self._suggestions
        try:
            schema = self.schema_for_question("overview of the most useful questions")
        except Exception:
            schema = self.get_schema()
        sys = (
            "You are a data analyst. Given the database schema, write "
            f"{n} DIVERSE, genuinely useful natural-language questions a user could ask THIS "
            "specific database. Mix simple lookups, aggregations, top-N, trends over time, "
            "filters, and joins across related tables. Each must be answerable from the schema "
            "and phrased naturally (no SQL). Keep each under ~12 words.\n"
            "Return ONLY a JSON array of strings."
        )
        try:
            resp = self.llm.invoke([("system", sys), ("human", f"SCHEMA\n------\n{schema}")])
            raw = resp.content if hasattr(resp, "content") else str(resp)
            if isinstance(raw, list):
                raw = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in raw)
            self._suggestions = _parse_suggestions(raw, n)
        except Exception as exc:  # pragma: no cover
            logger.warning("suggestion generation failed: %s", exc)
            self._suggestions = []
        return self._suggestions

    # ---- cross-table value locator (scales to large DBs) --------------------------
    def locate_value(self, value, mode: str = "exact", per_table_limit: int = 50,
                     tables: Optional[list] = None, max_total: int = 500) -> dict:
        """
        Find which tables/columns contain a value, with the matching rows for detail.

        Built for large databases:
          * Type-aware: only searches columns whose type can hold the value (skips the rest).
          * mode='exact' uses `col = :value` so it can use indexes (fast on millions of rows);
            mode='contains' uses CAST(col AS TEXT) LIKE '%value%' (full scan, slower).
          * One scan per table (OR'd conditions) with a per-table LIMIT and a global cap.
        Returns {value, mode, groups:[{table, columns, rowcount, rows}], tables_searched,
        total_matches, truncated}.
        """
        from sqlalchemy import text as sa_text

        value = str(value)
        vnum = _try_number(value)
        is_num = vnum is not None
        info = self.get_schema_structured()
        cand_tables = info.get("tables", [])
        if tables:
            wanted = set(tables)
            cand_tables = [t for t in cand_tables if t["name"] in wanted]
        quote = self.db.dialect.identifier_preparer.quote

        groups, total, searched, truncated = [], 0, 0, False
        with self.db.connect() as conn:
            for t in cand_tables:
                tname = t["name"]
                text_cols, num_cols = [], []
                for c in t.get("columns", []):
                    typ = (c.get("type") or "").upper()
                    if any(k in typ for k in ("BLOB", "BINARY", "BYTEA", "IMAGE")):
                        continue  # don't scan binary columns
                    if any(k in typ for k in ("INT", "DEC", "NUM", "REAL", "FLOA", "DOUB", "MONEY")):
                        num_cols.append(c["name"])
                    else:
                        text_cols.append(c["name"])  # text/date/other -> text-castable

                conds, params = [], {}
                if mode == "contains":
                    for i, col in enumerate(text_cols):
                        conds.append(f"CAST({quote(col)} AS TEXT) LIKE :p{i}")
                        params[f"p{i}"] = f"%{value}%"
                else:  # exact (index-friendly)
                    if text_cols:
                        conds.append("(" + " OR ".join(f"{quote(c)} = :pt" for c in text_cols) + ")")
                        params["pt"] = value
                    if is_num and num_cols:
                        conds.append("(" + " OR ".join(f"{quote(c)} = :pn" for c in num_cols) + ")")
                        params["pn"] = vnum
                if not conds:
                    continue

                sql = f"SELECT * FROM {quote(tname)} WHERE {' OR '.join(conds)} LIMIT {int(per_table_limit)}"
                searched += 1
                try:
                    res = conn.execute(sa_text(sql), params)
                    rows = [dict(r) for r in res.mappings().fetchmany(int(per_table_limit))]
                except Exception as exc:  # pragma: no cover - skip a table we can't scan
                    logger.warning("locate scan failed on %s: %s", tname, exc)
                    continue
                if not rows:
                    continue

                matched = set()
                for r in rows:
                    for col in text_cols + num_cols:
                        v = r.get(col)
                        if v is None:
                            continue
                        if mode == "contains":
                            if value.lower() in str(v).lower():
                                matched.add(col)
                        elif str(v) == value or (is_num and _try_number(v) == vnum):
                            matched.add(col)
                groups.append({"table": tname, "columns": sorted(matched),
                               "rowcount": len(rows), "rows": rows})
                total += len(rows)
                if total >= max_total:
                    truncated = True
                    break

        return {"value": value, "mode": mode, "groups": groups,
                "tables_searched": searched, "total_matches": total, "truncated": truncated}

    # ---- dashboard builder --------------------------------------------------------
    def run_readonly_sql(self, sql: str) -> list:
        """Execute a SELECT for a dashboard panel. Refuses anything that isn't read-only."""
        op = classify_sql(sql)
        if op != "DQL":
            raise ValueError("Only read-only SELECT queries are allowed for dashboards.")
        return self._execute(sql, op)["rows"]

    def generate_dashboard(self, prompt: str, max_panels: int = 6) -> list:
        """
        Ask the LLM to propose a set of insightful, chart-friendly analytical queries for a
        dashboard. Returns a list of {"title", "sql"}. Each SQL must be an aggregated read
        query (good for charts), grounded in the schema. The caller validates each result.
        """
        schema = self.schema_for_question(prompt or "overview dashboard")
        sys = (
            f"You are a senior BI analyst building a dashboard for a {self.dialect_name} database. "
            "Given the schema and the user's request, propose UP TO "
            f"{max_panels} DISTINCT, insightful analytical queries suitable for charts.\n"
            "RULES:\n"
            "1. Each query MUST be a single read-only SELECT.\n"
            "2. Return AGGREGATED results (GROUP BY + COUNT/SUM/AVG, top-N, or a single KPI) - "
            "never raw row dumps. Keep result sets small (<= ~20 rows) so they chart cleanly.\n"
            "3. Use ONLY tables/columns from the schema. Prefer meaningful business metrics.\n"
            "4. Make the panels varied (totals, breakdowns by category, trends over time, top-N).\n"
            'OUTPUT: ONLY a JSON array of objects like '
            '[{"title": "Sales by region", "sql": "SELECT ..."}]. No prose, no code fences other '
            "than the JSON."
        )
        human = f"SCHEMA\n------\n{schema}\n\nUSER REQUEST\n------------\n{prompt or 'A useful overview dashboard.'}"
        try:
            resp = self.llm.invoke([("system", sys), ("human", human)])
            raw = resp.content if hasattr(resp, "content") else str(resp)
            if isinstance(raw, list):
                raw = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in raw)
            return _parse_panel_specs(raw, max_panels)
        except Exception as exc:  # pragma: no cover
            logger.warning("dashboard generation failed: %s", exc)
            return []

    # ---- graph nodes --------------------------------------------------------------
    def _node_load_schema(self, state: AgentState) -> dict:
        # Question-aware: large schemas are narrowed via RAG schema linking.
        return {"schema": self.schema_for_question(state.get("question", ""))}

    def _node_generate_sql(self, state: AgentState) -> dict:
        sql = self._generate_sql(
            state["question"], state["schema"], state.get("conversation_history"),
            state.get("glossary"),
        )
        return {"sql": sql}

    def _node_classify(self, state: AgentState) -> dict:
        op = classify_sql(state["sql"])
        if op in ("EMPTY", "UNKNOWN"):
            return {"operation": op, "status": "error",
                    "error": f"Could not produce a valid single SQL statement (got {op})."}
        if op == "MULTI":
            return {"operation": op, "status": "error",
                    "error": "Refusing to run multiple statements at once for safety."}
        return {"operation": op, "needs_confirmation": requires_confirmation(op)}

    def _node_confirm(self, state: AgentState) -> dict:
        # This node contains ONLY the interrupt. When the graph resumes via Command(resume=...),
        # only this cheap node re-runs; schema + NL2SQL nodes already completed and are NOT redone.
        decision = interrupt({
            "type": "confirmation_required",
            "operation": state["operation"],
            "sql": state["sql"],
            "message": f"This is a {state['operation']} operation and will modify the database.",
            "buttons": ["confirm", "cancel"],
        })
        norm = str(decision).strip().lower()
        approved = norm in ("approve", "confirm", "yes", "true", "y", "ok")
        return {"decision": "approve" if approved else "cancel"}

    def _node_execute(self, state: AgentState) -> dict:
        try:
            res = self._execute(state["sql"], state["operation"])
        except Exception as exc:
            # Don't finalize here: stash the error and let the router decide whether to
            # self-heal (read queries only, capped) or fall through to exec_failed.
            return {"exec_error": f"{type(exc).__name__}: {exc}"}
        if state["operation"] in ("DDL", "DML"):
            self.schema_cache.invalidate()  # schema may have changed
            self.struct_cache.invalidate()
            self._linker = None             # rebuild the RAG index against the new schema
            self._suggestions = None        # regenerate suggestions for the new schema
        answer = self._summarize(state["question"], state["sql"], state["operation"],
                                 res["rows"], res["rowcount"])
        chart = self._recommend_chart(state["question"], state["sql"],
                                      state["operation"], res["rows"])
        return {"status": "completed", "exec_error": "", "rows": res["rows"],
                "rowcount": res["rowcount"], "answer": answer, "chart": chart}

    def _node_fix_sql(self, state: AgentState) -> dict:
        """
        Self-heal: send the failed SQL + DB error back to the LLM for one repair attempt.
        We only reach here for READ queries (see routing), and we re-classify the repaired
        statement so a 'fix' can never smuggle in an unconfirmed write.
        """
        retry_count = state.get("retry_count", 0) + 1
        try:
            fixed = self._fix_sql(state["question"], state["schema"],
                                  state["sql"], state.get("exec_error", ""))
        except Exception as exc:  # pragma: no cover - LLM call failure
            return {"retry_count": retry_count, "status": "error",
                    "error": f"Execution failed: {state.get('exec_error', exc)}"}
        op = classify_sql(fixed)
        if op != "DQL":
            return {"retry_count": retry_count, "status": "error",
                    "error": "Auto-fix produced a non-read statement; aborting for safety. "
                             f"Original error: {state.get('exec_error', '')}"}
        return {"sql": fixed, "operation": op, "retry_count": retry_count, "exec_error": ""}

    def _node_exec_failed(self, state: AgentState) -> dict:
        """Finalize a failed execution that we couldn't (or wouldn't) auto-heal."""
        return {"status": "error",
                "error": f"Execution failed: {state.get('exec_error', 'unknown error')}"}

    # ---- visualisation (best-effort; never breaks a query) ------------------------
    @staticmethod
    def _recommend_chart(question: str, sql: str, operation: str, rows: list) -> dict:
        try:
            from charts import recommend_chart
            return recommend_chart(question, sql, operation, rows)
        except Exception as exc:  # pragma: no cover - charts must never break execution
            logger.warning("chart recommendation failed: %s", exc)
            return {"type": "table", "x": None, "y": [], "z": None, "series": None,
                    "size": None, "lat": None, "lon": None, "lat2": None, "lon2": None,
                    "u": None, "v": None, "title": "", "reason": f"unavailable: {exc}",
                    "options": ["table"], "hide_table": False}

    def _node_cancelled(self, state: AgentState) -> dict:
        return {"status": "cancelled",
                "answer": "Operation cancelled by user. No changes were made."}

    # ---- routing ------------------------------------------------------------------
    @staticmethod
    def _route_after_classify(state: AgentState) -> str:
        if state.get("status") == "error":
            return "error_end"
        return "confirm" if state.get("needs_confirmation") else "execute"

    @staticmethod
    def _route_after_confirm(state: AgentState) -> str:
        return "execute" if state.get("decision") == "approve" else "cancelled"

    @staticmethod
    def _route_after_execute(state: AgentState) -> str:
        if state.get("status") == "completed":
            return "end"
        # Self-heal only READ queries, and only up to MAX_SQL_RETRIES. Writes that fail are
        # surfaced (re-running a changed write would bypass the user's confirmation).
        if (state.get("exec_error")
                and state.get("operation") == "DQL"
                and state.get("retry_count", 0) < MAX_SQL_RETRIES):
            return "fix"
        return "failed"

    @staticmethod
    def _route_after_fix(state: AgentState) -> str:
        # _node_fix_sql sets status='error' when it refuses the repair; otherwise retry.
        return "failed" if state.get("status") == "error" else "execute"

    def _build_graph(self):
        g = StateGraph(AgentState)
        g.add_node("load_schema", self._node_load_schema)
        g.add_node("generate_sql", self._node_generate_sql)
        g.add_node("classify", self._node_classify)
        g.add_node("confirm", self._node_confirm)
        g.add_node("execute", self._node_execute)
        g.add_node("fix_sql", self._node_fix_sql)
        g.add_node("exec_failed", self._node_exec_failed)
        g.add_node("cancelled", self._node_cancelled)

        g.add_edge(START, "load_schema")
        g.add_edge("load_schema", "generate_sql")
        g.add_edge("generate_sql", "classify")
        g.add_conditional_edges("classify", self._route_after_classify,
                                {"confirm": "confirm", "execute": "execute", "error_end": END})
        g.add_conditional_edges("confirm", self._route_after_confirm,
                                {"execute": "execute", "cancelled": "cancelled"})
        # execute -> (completed) END | (read failed, can retry) fix_sql | (else) exec_failed
        g.add_conditional_edges("execute", self._route_after_execute,
                                {"end": END, "fix": "fix_sql", "failed": "exec_failed"})
        # fix_sql -> execute (retry) | END (refused the repair; fix_sql set its own error)
        g.add_conditional_edges("fix_sql", self._route_after_fix,
                                {"execute": "execute", "failed": END})
        g.add_edge("exec_failed", END)
        g.add_edge("cancelled", END)
        return g.compile(checkpointer=self.checkpointer)

    # ---- public surface -----------------------------------------------------------
    def _result_from_state(self, state: dict, thread_id: str) -> dict:
        return {
            "thread_id": thread_id,
            "status": state.get("status", "unknown"),
            "operation": state.get("operation"),
            "sql": state.get("sql"),
            "rows": state.get("rows", []),
            "rowcount": state.get("rowcount"),
            "answer": state.get("answer", ""),
            "chart": state.get("chart"),
            "error": state.get("error"),
        }

    def process(self, question: str, thread_id: Optional[str] = None,
                conversation_history: Optional[list] = None,
                glossary: Optional[list] = None) -> dict:
        """
        Run NL2SQL. DQL executes immediately. A write pauses at the confirm node and returns
        status='awaiting_confirmation' with the proposed SQL.

        `conversation_history` is an optional list of prior {question, sql, answer} turns; the
        last few are injected into the prompt so follow-up questions resolve correctly.
        """
        thread_id = thread_id or str(uuid.uuid4())
        config = {"configurable": {"thread_id": thread_id}}
        out = self.graph.invoke(
            {"question": question, "conversation_history": conversation_history or [],
             "glossary": glossary or []},
            config=config,
        )

        interrupts = out.get("__interrupt__")
        if interrupts:
            payload = interrupts[0].value if hasattr(interrupts[0], "value") else interrupts[0]
            return {
                "thread_id": thread_id,
                "status": "awaiting_confirmation",
                "operation": payload.get("operation"),
                "sql": payload.get("sql"),
                "message": payload.get("message"),
                "buttons": payload.get("buttons", ["confirm", "cancel"]),
                "rows": [],
                "answer": "",
            }
        return self._result_from_state(out, thread_id)

    def confirm(self, thread_id: str, approve: bool) -> dict:
        """
        Resume a paused graph. Resuming continues AFTER the schema/NL2SQL nodes, so they are
        not re-run. approve=True -> execute the already-generated SQL; approve=False -> cancel.
        """
        config = {"configurable": {"thread_id": thread_id}}
        resume_value = "approve" if approve else "cancel"
        out = self.graph.invoke(Command(resume=resume_value), config=config)
        return self._result_from_state(out, thread_id)