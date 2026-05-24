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

import time
import re
import uuid
from typing import AsyncIterator, Optional
from dataclasses import dataclass, field
from loguru import logger

from app.llm.gateway import LLMGateway
from app.llm.task_router import TaskType
from app.database_comm.connection_manager import ConnectionManager
from app.database_comm.security import QuerySanitizer, SafetyAnalysis, RiskLevel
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


# ── State ────────────────────────────────────────────────────────────────────

@dataclass
class DBAgentState:
    """Mutable state flowing through the DB agent pipeline."""
    question: str
    connection_ids: list[str]
    schemas: list[dict] = field(default_factory=list)
    relevant_tables: list[str] = field(default_factory=list)
    generated_sql: str = ""
    sql_valid: bool = False
    validation_error: str = ""
    results: Optional[dict] = None
    answer: str = ""
    thinking_steps: list[dict] = field(default_factory=list)
    error: Optional[str] = None
    retry_count: int = 0
    max_retries: int = 2
    execution_time_ms: float = 0.0
    # New intent-aware fields
    intent: Optional[IntentResult] = None
    safety_analysis: Optional[SafetyAnalysis] = None
    requires_confirmation: bool = False
    confirmation_id: Optional[str] = None

    def add_step(self, agent: str, step: str, icon: str = "🔄"):
        self.thinking_steps.append({
            "agent": agent, "step": step, "icon": icon,
            "timestamp": time.time(),
        })


# ── Schema Prompt Builder ────────────────────────────────────────────────────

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
                cols.append(f"  {c['name']} {c['data_type']}{pk}{fk}")
            row_count = f"  -- {table.get('row_count', '?')} rows" if table.get('row_count') is not None else ""
            qualified = table['name'] if no_prefix else f"{alias}.{table['name']}"
            col_block = "\n".join(cols)
            parts.append(f"TABLE {qualified}{row_count}\n{col_block}")
    return "\n\n".join(parts)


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
                             "foreign_key": c.foreign_key}
                            for c in t.columns
                        ]
                    }
                    for t in schema.tables
                ]
            })
        except Exception as e:
            logger.warning(f"Schema load failed for {conn_id}: {e}")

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


async def generate_sql(state: DBAgentState) -> DBAgentState:
    """Use LLM to generate SQL from natural language question + schema context."""
    state.add_step("query_generator", "Generating SQL from your question...", "🤖")

    schema_text = _build_schema_text(state.schemas)
    intent = state.intent

    # Build intent-aware prompt
    if intent and intent.is_write:
        intent_instruction = f"""
The user wants to perform a {intent.operation} operation.
Generate the appropriate {intent.operation} SQL statement.
You ARE allowed to generate {intent.operation} statements — this has been pre-authorized.
"""
    else:
        intent_instruction = """
Generate a SELECT query to answer the user's question.
"""

    prompt = f"""You are a DuckDB SQL expert. Generate a single SQL query that answers the user's question.

DATABASE SCHEMA:
{schema_text}

OPERATION TYPE: {intent.operation if intent else 'SELECT'}
{intent_instruction}

CRITICAL RULES — follow these exactly:
1. ALWAYS reference tables using the full qualified name: alias.table_name
   - Correct:   SELECT * FROM sakila_master.payment LIMIT 10
   - WRONG:     SELECT * FROM payment
   - WRONG:     SELECT '/path/to/file.db' AS table_name
2. Use DuckDB SQL syntax (not MySQL, not PostgreSQL)
3. For SELECT queries: add LIMIT 200 unless the user asks for aggregation/counts only
4. Return ONLY the SQL query — no explanations, no markdown code fences
5. For counting rows across tables use subqueries, not file paths
6. When the user asks about "tables", query the schema info already provided above

USER QUESTION: {state.question}

{f'PREVIOUS ERROR (fix this): {state.validation_error}' if state.validation_error else ''}
{f'SCHEMA CONTEXT FOR ERROR: {schema_text[:500]}' if state.validation_error else ''}

SQL:"""

    try:
        gateway = LLMGateway.get_instance()
        sql = await gateway.generate(
            prompt=prompt,
            system_instruction=(
                f"You are a DuckDB SQL expert. Generate precise, efficient SQL queries. "
                f"ALWAYS use the full qualified table name (alias.table_name) as shown in the schema. "
                f"Never use file paths as table names. Return only the SQL query, nothing else."
                f"{' You are generating a ' + intent.operation + ' statement.' if intent and intent.is_write else ''}"
            ),
            temperature=0.05,
            max_tokens=600,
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
                f"SQL validated — {intent.operation} operation, "
                f"risk: {safety.risk_level.value}, "
                f"{'confirmation required' if intent.requires_confirmation else 'safe to execute'}",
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

    results_text = f"Columns: {', '.join(columns)}\n"
    results_text += f"Total rows returned: {row_count}\n"
    results_text += "Sample data:\n"
    for row in preview_rows:
        results_text += "  " + " | ".join(str(v) if v is not None else "NULL" for v in row) + "\n"

    prompt = f"""You are a helpful data analyst. Summarize the SQL query results to answer the user's question.

USER QUESTION: {state.question}
SQL EXECUTED: {state.generated_sql}
ROWS RETURNED: {row_count}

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


# ── Main Agent Runner ────────────────────────────────────────────────────────

class DBAgent:
    """
    Intent-aware DB agent: Detect → Analyze → Generate → Validate → (Confirm) → Execute → Format.
    With retry loop on validation/execution failures.
    """

    def __init__(self, conn_manager: ConnectionManager):
        self.conn_manager = conn_manager

    async def run(
        self, question: str, connection_ids: list[str]
    ) -> DBAgentState:
        """Execute the full NL-to-SQL pipeline (non-streaming)."""
        state = DBAgentState(question=question, connection_ids=connection_ids)

        # Step 1: Detect intent
        state = await detect_intent(state)

        # Step 2: Analyze schema
        state = await analyze_schema(state, self.conn_manager)
        if not state.schemas:
            state.error = "No schemas loaded — check connections"
            return state

        # Step 3-4: Generate → Validate (with retries)
        for attempt in range(state.max_retries + 1):
            state.retry_count = attempt
            state = await generate_sql(state)
            if state.error:
                return state

            state = await validate_sql(state)
            if not state.sql_valid:
                if attempt < state.max_retries:
                    state.add_step("agent", f"Retrying SQL generation (attempt {attempt + 2})...", "🔄")
                    continue
                else:
                    state.error = f"SQL validation failed after {state.max_retries + 1} attempts"
                    return state

            # Step 5: For write operations, check if confirmation is required
            if state.requires_confirmation:
                confirmation_id = str(uuid.uuid4())
                state.confirmation_id = confirmation_id
                _pending_confirmations[confirmation_id] = PendingConfirmation(
                    confirmation_id=confirmation_id,
                    sql=state.generated_sql,
                    intent=state.intent,
                    safety=state.safety_analysis,
                    state=state,
                )
                # Return without executing — confirmation needed
                state.add_step(
                    "agent",
                    f"Awaiting confirmation for {state.intent.operation} operation",
                    "⏸️",
                )
                return state

            # Step 6: Execute (read-only)
            is_read = state.intent is None or state.intent.intent == QueryIntent.READ
            state = await execute_sql(state, self.conn_manager, read_only=is_read)

            if state.error and "Execution failed" in state.error:
                if attempt < state.max_retries:
                    state.validation_error = state.error
                    state.error = None
                    state.add_step("agent", f"Retrying after execution error (attempt {attempt + 2})...", "🔄")
                    continue
                else:
                    return state
            break

        # Step 7: Format results
        state = await format_results(state)
        return state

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

    async def run_stream(
        self, question: str, connection_ids: list[str]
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
        state = DBAgentState(question=question, connection_ids=connection_ids)
        start_time = time.perf_counter()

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

        # Step 2: Analyze schema
        state = await analyze_schema(state, self.conn_manager)
        for step in state.thinking_steps[-len(state.schemas) - 1:]:
            yield {"type": "thinking", "data": step}

        if not state.schemas:
            yield {"type": "error", "data": "No schemas loaded — check your connections"}
            return

        # Step 3-4: Generate → Validate (with retries)
        for attempt in range(state.max_retries + 1):
            state.retry_count = attempt
            prev_steps = len(state.thinking_steps)

            state = await generate_sql(state)
            for step in state.thinking_steps[prev_steps:]:
                yield {"type": "thinking", "data": step}
            if state.error:
                yield {"type": "error", "data": state.error}
                return

            # Yield SQL
            yield {"type": "sql", "data": state.generated_sql}

            prev_steps = len(state.thinking_steps)
            state = await validate_sql(state)
            for step in state.thinking_steps[prev_steps:]:
                yield {"type": "thinking", "data": step}

            if not state.sql_valid:
                if attempt < state.max_retries:
                    yield {"type": "thinking", "data": {
                        "agent": "agent", "step": f"Retrying (attempt {attempt + 2})...", "icon": "🔄"
                    }}
                    continue
                else:
                    # Exhausted retries — ask for clarification
                    yield {
                        "type": "clarification_needed",
                        "data": (
                            f"I couldn't generate a valid SQL query after {state.max_retries + 1} attempts. "
                            f"Last error: {state.validation_error}\n\n"
                            f"Could you rephrase your question or provide more details?"
                        ),
                    }
                    return

            # Step 5: For write operations, pause for confirmation
            if state.requires_confirmation:
                confirmation_id = str(uuid.uuid4())
                state.confirmation_id = confirmation_id
                _pending_confirmations[confirmation_id] = PendingConfirmation(
                    confirmation_id=confirmation_id,
                    sql=state.generated_sql,
                    intent=state.intent,
                    safety=state.safety_analysis,
                    state=state,
                )

                # Yield safety analysis
                if state.safety_analysis:
                    yield {
                        "type": "safety_analysis",
                        "data": {
                            "operation": state.safety_analysis.operation,
                            "target_tables": state.safety_analysis.target_tables,
                            "risk_level": state.safety_analysis.risk_level.value,
                            "estimated_affected_rows": state.safety_analysis.estimated_affected_rows,
                            "warnings": state.safety_analysis.warnings,
                            "is_safe": state.safety_analysis.is_safe,
                        },
                    }

                # Yield confirmation required event — UI pauses here
                yield {
                    "type": "confirmation_required",
                    "data": {
                        "confirmation_id": confirmation_id,
                        "sql": state.generated_sql,
                        "operation": state.intent.operation,
                        "risk_level": state.intent.risk_level,
                        "summary": state.intent.summary,
                        "requires_typed_confirmation": state.intent.operation in ("DELETE", "DROP TABLE", "TRUNCATE"),
                    },
                }

                # Done — further execution happens via execute_confirmed()
                total_ms = (time.perf_counter() - start_time) * 1000
                yield {"type": "done", "data": {
                    "total_ms": round(total_ms, 1),
                    "awaiting_confirmation": True,
                    "confirmation_id": confirmation_id,
                }}
                return

            # Step 6: Execute (read-only)
            prev_steps = len(state.thinking_steps)
            state = await execute_sql(state, self.conn_manager, read_only=True)
            for step in state.thinking_steps[prev_steps:]:
                yield {"type": "thinking", "data": step}

            if state.error and "Execution failed" in state.error:
                if attempt < state.max_retries:
                    state.validation_error = state.error
                    state.error = None
                    continue
                else:
                    yield {"type": "error", "data": state.error}
                    return
            break

        # Yield results
        if state.results:
            yield {"type": "results", "data": state.results}

        # Step 7: Format
        prev_steps = len(state.thinking_steps)
        state = await format_results(state)
        for step in state.thinking_steps[prev_steps:]:
            yield {"type": "thinking", "data": step}

        # Stream the answer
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
