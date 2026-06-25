"""nl2sql package: natural-language SQL over Amazon Bedrock DeepSeek-R1.

Works across MySQL, PostgreSQL, Microsoft SQL Server, and SQLite — via server credentials,
SQLAlchemy URLs, local .db/.sqlite files, or .sql script/dump files.
"""
from engine import (
    NL2SQLEngine,
    classify_sql,
    extract_sql,
    requires_confirmation,
    build_bedrock_llm,
    preflight_bedrock_access,
    reflect_schema,
    reflect_mysql_schema,        # backward-compatible alias
    build_system_prompt,
    MASTER_SYSTEM_PROMPT,
    MASTER_SYSTEM_PROMPT_TEMPLATE,
    DIALECT_HINTS,
)
from connection import (
    make_db_url,
    create_db_engine,
    engine_from_credentials,
    engine_from_sqlite_file,
    load_sql_script,
    normalize_dialect,
    looks_like_sqlite_file,
    looks_like_sql_script,
)

__all__ = [
    "NL2SQLEngine",
    "classify_sql",
    "extract_sql",
    "requires_confirmation",
    "build_bedrock_llm",
    "preflight_bedrock_access",
    "reflect_schema",
    "reflect_mysql_schema",
    "build_system_prompt",
    "MASTER_SYSTEM_PROMPT",
    "MASTER_SYSTEM_PROMPT_TEMPLATE",
    "DIALECT_HINTS",
    "make_db_url",
    "create_db_engine",
    "engine_from_credentials",
    "engine_from_sqlite_file",
    "load_sql_script",
    "normalize_dialect",
    "looks_like_sqlite_file",
    "looks_like_sql_script",
]