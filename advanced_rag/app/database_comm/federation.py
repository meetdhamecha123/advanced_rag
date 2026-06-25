"""
Federation — execute a single SQL query across MULTIPLE connections.

Each connector normally owns its own in-memory DuckDB. To JOIN data living in
different databases (e.g. MySQL + SQLite + CSV), we open ONE DuckDB session and
ATTACH every selected source into it under a unique alias, then run the query.

Read-only by design: cross-database writes/transactions aren't supported, so
writes always go through the owning connector's single-connection path.
"""

import asyncio
import time
from typing import Optional

import duckdb
from loguru import logger

from app.database_comm.connectors.base_connector import QueryResult


def _unique_alias(base: str, used: set[str]) -> str:
    """Return an alias not already in `used` (append _2, _3, … on collision)."""
    base = (base or "db").replace(" ", "_").replace("-", "_") or "db"
    if base not in used:
        used.add(base)
        return base
    i = 2
    while f"{base}_{i}" in used:
        i += 1
    alias = f"{base}_{i}"
    used.add(alias)
    return alias


class FederationManager:
    """Builds a shared DuckDB session over several connectors and runs reads."""

    @staticmethod
    def assign_aliases(specs: list[dict]) -> list[dict]:
        """Given per-connection attach specs, assign a unique alias to each.

        Each spec dict gets an added "alias" key. Returns the same list.
        """
        used: set[str] = set()
        for spec in specs:
            spec["alias"] = _unique_alias(spec.get("default_alias") or spec.get("type", "db"), used)
        return specs

    @staticmethod
    def _attach_all(conn, specs: list[dict]) -> None:
        for ext in ("sqlite", "mysql"):
            try:
                conn.load_extension(ext)
            except Exception:
                try:
                    conn.install_extension(ext)
                    conn.load_extension(ext)
                except Exception:
                    pass  # extension may be unavailable; only needed for that type

        for spec in specs:
            alias = spec["alias"]
            kind = spec.get("type")
            if kind == "sqlite" and spec.get("path"):
                conn.execute(f"ATTACH '{spec['path']}' AS {alias} (TYPE SQLITE, READ_ONLY)")
            elif kind == "mysql" and spec.get("dsn"):
                conn.execute(f"ATTACH '{spec['dsn']}' AS {alias} (TYPE MYSQL, READ_ONLY)")
            elif kind == "file" and spec.get("path"):
                fp = str(spec["path"]).replace("\\", "/")
                suffix = spec.get("suffix", "")
                if suffix in (".csv", ".tsv"):
                    conn.execute(f"CREATE TABLE {alias} AS SELECT * FROM read_csv_auto('{fp}')")
                elif suffix == ".parquet":
                    conn.execute(f"CREATE TABLE {alias} AS SELECT * FROM read_parquet('{fp}')")
                elif suffix == ".json":
                    conn.execute(f"CREATE TABLE {alias} AS SELECT * FROM read_json_auto('{fp}')")

    @classmethod
    async def execute_query(
        cls, specs: list[dict], sql: str, page: int = 1, page_size: int = 200,
    ) -> QueryResult:
        """Attach every spec into one DuckDB session and run a read query."""
        def _run():
            conn = duckdb.connect(":memory:")
            try:
                cls._attach_all(conn, specs)
                start = time.perf_counter()
                pg_sql = sql if "LIMIT" in sql.upper() else f"{sql} LIMIT {page_size} OFFSET {(page-1)*page_size}"
                r = conn.execute(pg_sql)
                cols = [d[0] for d in r.description]
                rows = [list(row) for row in r.fetchall()]
                ms = (time.perf_counter() - start) * 1000
                try:
                    total = conn.execute(f"SELECT COUNT(*) FROM ({sql}) AS _s").fetchone()[0]
                except Exception:
                    total = None
                return QueryResult(columns=cols, rows=rows, row_count=len(rows),
                                   total_rows=total, execution_time_ms=round(ms, 2), query=pg_sql)
            finally:
                conn.close()

        return await asyncio.to_thread(_run)
