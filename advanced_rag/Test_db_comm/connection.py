"""
nl2sql/connection.py
====================
Backend-agnostic connection helpers. Everything funnels into a SQLAlchemy Engine, so the
rest of the system (schema reflection, execution, the LangGraph flow) is identical regardless
of where the data lives.
 
Supported targets
-----------------
  * Server-side / online DBs via credentials:  MySQL, PostgreSQL, Microsoft SQL Server
  * Local database files:                       SQLite (.db / .sqlite / .sqlite3)
  * SQL script/dump files (.sql):               loaded into a target DB (in-memory SQLite by default)
  * Any explicit SQLAlchemy URL string
 
Driver matrix (override with driver=...):
  mysql       -> pymysql        (pip install PyMySQL)
  postgresql  -> psycopg2       (pip install psycopg2-binary)  | or driver="psycopg" for psycopg3
  mssql       -> pyodbc         (needs an ODBC driver)         | or driver="pymssql"
  sqlite      -> built-in
"""

from __future__ import annotations
 
import os
from dataclasses import dataclass, field
from typing import Optional
 
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine, make_url

# Normalise aliases the user might type
_DIALECT_ALIASES = {
    "postgres": "postgresql",
    "postgresql": "postgresql",
    "psql": "postgresql",
    "mysql": "mysql",
    "mariadb": "mysql",
    "mssql": "mssql",
    "sqlserver": "mssql",
    "sql_server": "mssql",
    "sqlite": "sqlite",
    "sqlite3": "sqlite",
}

_DEFAULT_DRIVERS = {
    "mysql": "pymysql",
    "postgresql": "psycopg2",
    "mssql": "pyodbc",
    "sqlite": None,  # built-in
}

_DEFAULT_PORTS = {
    "mysql": 3306,
    "postgresql": 5432,
    "mssql": 1433,
}

_SQLITE_EXTS = (".db", ".sqlite", ".sqlite3")

def normalize_dialect(dialect: str) -> str:
    key = (dialect or "").strip().lower()
    if key not in _DIALECT_ALIASES:
        raise ValueError(
            f"Unknown dialect {dialect!r}. Use one of: "
            "mysql, postgresql, mssql, sqlite (aliases: postgres, mariadb, sqlserver)."
        )
    return _DIALECT_ALIASES[key]


def make_db_url(
    dialect: str,
    *,
    host: Optional[str] = None,
    port: Optional[int] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    database: Optional[str] = None,
    driver: Optional[str] = None,
    odbc_driver: Optional[str] = None,
    query: Optional[dict] = None,
) -> URL:

    """
    Build a SQLAlchemy URL from discrete credentials. Passwords with special characters are
    handled safely by URL.create (no manual escaping needed). Returns a URL object;
    create_engine() accepts it directly.
    """
    d = normalize_dialect(dialect)
 
    if d == "sqlite":
        # database is a file path or ':memory:'
        return URL.create("sqlite", database=database or ":memory:")
 
    drivername = f"{d}+{driver or _DEFAULT_DRIVERS[d]}"
    q = dict(query or {})
 
    if d == "mssql" and (driver or _DEFAULT_DRIVERS["mssql"]) == "pyodbc":
        # pyodbc needs an ODBC driver name; default to the modern MS driver and
        # accept self-signed certs which is common for dev SQL Server instances.
        q.setdefault("driver", odbc_driver or "ODBC Driver 18 for SQL Server")
        q.setdefault("TrustServerCertificate", "yes")
 
    return URL.create(
        drivername,
        username=username,
        password=password,
        host=host,
        port=port or _DEFAULT_PORTS.get(d),
        database=database,
        query=q,
    )
 

def create_db_engine(url, **engine_kwargs) -> Engine:
    """Create an Engine from a URL string or URL object, with sane defaults."""
    if isinstance(url, str):
        url = make_url(url)
    engine_kwargs.setdefault("pool_pre_ping", True)
    if url.get_backend_name() == "sqlite":
        engine_kwargs.pop("pool_pre_ping", None)  # not meaningful for sqlite
    return create_engine(url, **engine_kwargs)
 

def engine_from_credentials(dialect: str, **creds) -> Engine:
    """Convenience: credentials -> URL -> Engine."""
    engine_kwargs = {k: creds.pop(k) for k in list(creds) if k in ("echo", "pool_size", "pool_pre_ping")}
    return create_db_engine(make_db_url(dialect, **creds), **engine_kwargs)
 

def engine_from_sqlite_file(path: str) -> Engine:
    """Open a local SQLite database file (.db/.sqlite/.sqlite3). Created if it doesn't exist."""
    abs_path = os.path.abspath(path)
    return create_engine(URL.create("sqlite", database=abs_path))
 
@dataclass
class ScriptLoadReport:
    target_url: str
    statements_total: int = 0
    statements_ok: int = 0
    errors: list = field(default_factory=list)  # list of (index, statement_snippet, error)
 
    @property
    def ok(self) -> bool:
        return not self.errors


def load_sql_script(
    script_path: str,
    target_engine: Optional[Engine] = None,
    target_url=None,
    strict: bool = False,
    encoding: str = "utf-8",
):
    """
    Load a .sql script/dump into a database and return (engine, ScriptLoadReport).
 
    By default the script is loaded into a fresh in-memory SQLite database. To load into a real
    server (e.g. restore a dump into Postgres), pass target_engine or target_url.
 
    Cross-dialect note (honest): a .sql file is not itself a database. A dump produced by one
    engine can contain dialect-specific syntax the target won't accept. This loader splits with
    sqlparse and runs statements one by one; with strict=False it skips statements that fail and
    records them in the report, so you get a usable partial DB plus a clear list of what didn't
    load. Use a matching target engine for full fidelity.
    """
    import sqlparse
 
    if target_engine is None:
        if target_url is not None:
            target_engine = create_db_engine(target_url)
        else:
            # in-memory SQLite that persists for the life of this engine
            target_engine = create_engine("sqlite+pysqlite:///:memory:")
 
    with open(script_path, "r", encoding=encoding) as fh:
        raw = fh.read()
 
    statements = [s.strip() for s in sqlparse.split(raw) if s.strip().rstrip(";").strip()]
    report = ScriptLoadReport(target_url=str(target_engine.url), statements_total=len(statements))
 
    with target_engine.begin() as conn:
        for i, stmt in enumerate(statements):
            try:
                conn.execute(text(stmt))
                report.statements_ok += 1
            except Exception as exc:
                if strict:
                    raise
                report.errors.append((i, stmt[:120], str(exc).splitlines()[0]))
    return target_engine, report
 

def looks_like_sqlite_file(path: str) -> bool:
    return path.lower().endswith(_SQLITE_EXTS)
  
def looks_like_sql_script(path: str) -> bool:
    return path.lower().endswith(".sql")
