"""
mcp_server.py
=============
FastMCP server exposing the NL2SQL engine as MCP tools.

Decorator-version safety: the real logic lives in the NL2SQLEngine (plain methods). The
@mcp.tool() functions are THIN wrappers. We never depend on what the decorator returns
(FunctionTool in v2 vs. the original function in v3), so this works on FastMCP v2 and v3.

Confirmation model:
  * ask_database(question)  -> read queries return results immediately; writes return
                               status='awaiting_confirmation' plus the proposed SQL and a
                               thread_id, which the UI renders with [confirm] / [cancel] buttons.
  * confirm_execution(thread_id)  -> resumes and runs the already-generated SQL (no re-NL2SQL).
  * cancel_execution(thread_id)   -> resumes and discards.

Run:  python mcp_server.py        (stdio transport, for Claude Desktop / MCP Inspector)
"""
from __future__ import annotations

import os
from fastmcp import FastMCP

from engine import NL2SQLEngine, preflight_bedrock_access

mcp = FastMCP("nl2sql")

# ---- single shared engine, lazily built -------------------------------------------
_engine: NL2SQLEngine | None = None


def get_engine() -> NL2SQLEngine:
    """
    Build the engine from environment. Connection is resolved in this priority:
      1) DATABASE_URL                  any SQLAlchemy URL (mysql+pymysql / postgresql+psycopg2 /
                                       mssql+pyodbc / sqlite:///...)
      2) DB_SOURCE                     a path to a .db/.sqlite file or a .sql script
      3) discrete credentials:        DB_DIALECT + DB_HOST/DB_PORT/DB_USER/DB_PASSWORD/DB_NAME
    Bedrock is configured via BEDROCK_MODEL_ID + AWS_REGION.
    Legacy MYSQL_URL is still honoured.
    """
    global _engine
    if _engine is not None:
        return _engine

    model_id = os.environ.get("BEDROCK_MODEL_ID", "us.deepseek.r1-v1:0")
    region = os.environ.get("AWS_REGION", "ap-south-1")
    llm_kw = dict(model_id=model_id, region_name=region)

    url = os.environ.get("DATABASE_URL") or os.environ.get("MYSQL_URL")
    source = os.environ.get("DB_SOURCE")
    dialect = os.environ.get("DB_DIALECT")

    if url:
        _engine = NL2SQLEngine.from_url(url, **llm_kw)
    elif source:
        _engine = NL2SQLEngine.open(source, **llm_kw)
    elif dialect:
        _engine = NL2SQLEngine.from_credentials(
            dialect,
            host=os.environ.get("DB_HOST"),
            port=int(os.environ["DB_PORT"]) if os.environ.get("DB_PORT") else None,
            username=os.environ.get("DB_USER"),
            password=os.environ.get("DB_PASSWORD"),
            database=os.environ.get("DB_NAME"),
            driver=os.environ.get("DB_DRIVER"),
            odbc_driver=os.environ.get("DB_ODBC_DRIVER"),
            db_schema=os.environ.get("DB_SCHEMA"),
            **llm_kw,
        )
    else:
        raise RuntimeError(
            "No database configured. Set DATABASE_URL, or DB_SOURCE (a .db/.sqlite/.sql path), "
            "or DB_DIALECT + DB_HOST/DB_USER/DB_PASSWORD/DB_NAME."
        )
    return _engine


# ---- core callables (testable without MCP) ----------------------------------------
def _ask_database(question: str) -> dict:
    return get_engine().process(question)


def _confirm_execution(thread_id: str) -> dict:
    return get_engine().confirm(thread_id, approve=True)


def _cancel_execution(thread_id: str) -> dict:
    return get_engine().confirm(thread_id, approve=False)


def _get_schema(force_refresh: bool = False) -> str:
    return get_engine().get_schema(force_refresh=force_refresh)


def _check_bedrock() -> dict:
    return preflight_bedrock_access(
        model_id=os.environ.get("BEDROCK_MODEL_ID", "us.deepseek.r1-v1:0"),
        region_name=os.environ.get("AWS_REGION", "ap-south-1"),
    )


# ---- MCP tool wrappers ------------------------------------------------------------
@mcp.tool()
def ask_database(question: str) -> dict:
    """Ask the connected database a question in plain English.

    Read queries (SELECT/SHOW/...) run immediately and return rows + a natural-language answer.
    Writes (INSERT/UPDATE/DELETE/CREATE/ALTER/DROP/...) are NOT executed yet: this returns
    status='awaiting_confirmation' with the proposed SQL and a thread_id. Show the user the SQL
    with confirm/cancel buttons, then call confirm_execution or cancel_execution with that id.
    """
    return _ask_database(question)


@mcp.tool()
def confirm_execution(thread_id: str) -> dict:
    """Confirm and run the pending write for the given thread_id (the [confirm] button).

    Resumes the paused workflow and executes the SQL that was already generated; it does NOT
    re-fetch the schema or regenerate the SQL.
    """
    return _confirm_execution(thread_id)


@mcp.tool()
def cancel_execution(thread_id: str) -> dict:
    """Cancel the pending write for the given thread_id (the [cancel] button). Nothing is changed."""
    return _cancel_execution(thread_id)


@mcp.tool()
def get_schema(force_refresh: bool = False) -> str:
    """Return the current database schema (cached). Set force_refresh=True to re-reflect."""
    return _get_schema(force_refresh)


@mcp.tool()
def check_bedrock_access() -> dict:
    """Verify the AWS account has access to the configured DeepSeek model on Bedrock."""
    return _check_bedrock()


if __name__ == "__main__":
    mcp.run()  # stdio transport by default