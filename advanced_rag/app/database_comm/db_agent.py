"""
DB Agent — LangGraph-powered NL-to-SQL ReAct agent for database queries.

Flow:
  1. AnalyzeSchema → identify relevant tables from user's question
  2. GenerateSQL → use LLM to convert natural language → SQL
  3. ValidateSQL → sanitize + syntax check
  4. ExecuteSQL → run via DuckDB federation
  5. FormatResults → summarize results in natural language

Supports streaming via SSE (yields thinking steps + answer tokens).
"""

import time
import json
import re
from typing import AsyncIterator, Optional
from dataclasses import dataclass, field
from loguru import logger

from app.llm.gateway import LLMGateway
from app.llm.task_router import TaskType
from app.database_comm.connection_manager import ConnectionManager
from app.database_comm.security import QuerySanitizer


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

    prompt = f"""You are a DuckDB SQL expert. Generate a single SQL query that answers the user's question.

DATABASE SCHEMA:
{schema_text}

CRITICAL RULES — follow these exactly:
1. ALWAYS reference tables using the full qualified name: alias.table_name
   - Correct:   SELECT * FROM sakila_master.payment LIMIT 10
   - WRONG:     SELECT * FROM payment
   - WRONG:     SELECT '/path/to/file.db' AS table_name
2. Use DuckDB SQL syntax (not MySQL, not PostgreSQL)
3. Always add LIMIT 200 unless the user asks for aggregation/counts only
4. Only generate SELECT queries — no INSERT, UPDATE, DELETE, DROP
5. Return ONLY the SQL query — no explanations, no markdown code fences
6. For counting rows across tables use subqueries, not file paths
7. When the user asks about "tables", query the schema info already provided above

EXAMPLE — To count rows per table:
  SELECT 'payment' AS table_name, COUNT(*) AS row_count FROM sakila_master.payment
  UNION ALL
  SELECT 'customer' AS table_name, COUNT(*) AS row_count FROM sakila_master.customer
  ORDER BY row_count DESC

USER QUESTION: {state.question}

{f'PREVIOUS ERROR (fix this): {state.validation_error}' if state.validation_error else ''}

SQL:"""

    try:
        gateway = LLMGateway.get_instance()
        sql = await gateway.generate(
            prompt=prompt,
            system_instruction=(
                "You are a DuckDB SQL expert. Generate precise, efficient SQL queries. "
                "ALWAYS use the full qualified table name (alias.table_name) as shown in the schema. "
                "Never use file paths as table names. Return only the SQL query, nothing else."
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
    """Sanitize the generated SQL via the security layer."""
    state.add_step("validator", "Validating SQL for safety...", "🔒")

    try:
        sanitized = QuerySanitizer.sanitize(state.generated_sql, read_only=True)
        state.generated_sql = sanitized
        state.sql_valid = True
        state.validation_error = ""
        state.add_step("validator", "SQL validated — read-only, safe to execute", "✅")
    except ValueError as e:
        state.sql_valid = False
        state.validation_error = str(e)
        state.add_step("validator", f"Validation failed: {str(e)}", "⚠️")

    return state


async def execute_sql(state: DBAgentState, conn_manager: ConnectionManager) -> DBAgentState:
    """Execute the validated SQL via DuckDB federation."""
    state.add_step("executor", "Executing query...", "⚡")

    conn_id = state.connection_ids[0] if state.connection_ids else None
    if not conn_id:
        state.error = "No connection selected"
        return state

    try:
        start = time.perf_counter()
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
        state.execution_time_ms = elapsed
        state.add_step(
            "executor",
            f"Query returned {result.row_count} rows in {elapsed:.1f}ms",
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
    ReAct-style DB agent: Analyze → Generate → Validate → Execute → Format.
    With retry loop on validation/execution failures.
    """

    def __init__(self, conn_manager: ConnectionManager):
        self.conn_manager = conn_manager

    async def run(
        self, question: str, connection_ids: list[str]
    ) -> DBAgentState:
        """Execute the full NL-to-SQL pipeline (non-streaming)."""
        state = DBAgentState(question=question, connection_ids=connection_ids)

        state = await analyze_schema(state, self.conn_manager)
        if not state.schemas:
            state.error = "No schemas loaded — check connections"
            return state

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

            state = await execute_sql(state, self.conn_manager)
            if state.error and "Execution failed" in state.error:
                if attempt < state.max_retries:
                    state.validation_error = state.error
                    state.error = None
                    state.add_step("agent", f"Retrying after execution error (attempt {attempt + 2})...", "🔄")
                    continue
                else:
                    return state
            break

        state = await format_results(state)
        return state

    async def run_stream(
        self, question: str, connection_ids: list[str]
    ) -> AsyncIterator[dict]:
        """
        Streaming version: yields SSE events as the agent works.

        Event types:
          {"type": "thinking", "data": {...}}  — step updates
          {"type": "sql", "data": "SELECT ..."}  — generated SQL
          {"type": "results", "data": {...}}  — query results (columns + rows)
          {"type": "text", "data": "..."}  — answer text chunks
          {"type": "done", "data": {...}}  — completion metadata
          {"type": "error", "data": "..."}  — error message
        """
        state = DBAgentState(question=question, connection_ids=connection_ids)
        start_time = time.perf_counter()

        # Step 1: Analyze schema
        state = await analyze_schema(state, self.conn_manager)
        for step in state.thinking_steps:
            yield {"type": "thinking", "data": step}

        if not state.schemas:
            yield {"type": "error", "data": "No schemas loaded — check your connections"}
            return

        # Step 2-4: Generate → Validate → Execute (with retries)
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
                    yield {"type": "error", "data": f"SQL validation failed after {state.max_retries + 1} attempts"}
                    return

            prev_steps = len(state.thinking_steps)
            state = await execute_sql(state, self.conn_manager)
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

        # Step 5: Format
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
        }}
