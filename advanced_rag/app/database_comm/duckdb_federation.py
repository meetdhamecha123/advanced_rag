import asyncio, re, time
from typing import Optional
import duckdb
from loguru import logger
from app.database_comm.connectors.base import QueryResult
from app.database_comm.security import QuerySanitizer


class DuckDBFederation:
    def __init__(self):
        self._conn = duckdb.connect(":memory:")
        self._result_cache: dict = {}
        self._cache_max_size = 100
        logger.info("DuckDB federation engine initialized")

    async def execute(self, sql: str, read_only=True, page=1, page_size=50, use_cache=True) -> QueryResult:
        sanitized = QuerySanitizer.sanitize(sql, read_only=read_only)
        cache_key = f"{sanitized}:p{page}:s{page_size}"
        if use_cache and cache_key in self._result_cache:
            return self._result_cache[cache_key]

        offset = (page - 1) * page_size

        def _exec():
            start = time.perf_counter()
            exec_sql = sanitized if "LIMIT" in sanitized.upper() else f"{sanitized} LIMIT {page_size} OFFSET {offset}"
            r = self._conn.execute(exec_sql)
            cols = [d[0] for d in r.description]
            rows = [list(row) for row in r.fetchall()]
            ms = (time.perf_counter() - start) * 1000
            try:
                base = re.sub(r"\s+LIMIT\s+\d+(\s+OFFSET\s+\d+)?", "", sanitized, flags=re.IGNORECASE)
                total = self._conn.execute(f"SELECT COUNT(*) FROM ({base}) AS _c").fetchone()[0]
            except Exception:
                total = len(rows)
            return QueryResult(columns=cols, rows=rows, row_count=len(rows), total_rows=total,
                               execution_time_ms=round(ms,2), query=exec_sql)

        result = await asyncio.to_thread(_exec)
        if use_cache:
            if len(self._result_cache) >= self._cache_max_size:
                del self._result_cache[next(iter(self._result_cache))]
            self._result_cache[cache_key] = result
        return result

    def clear_cache(self):
        self._result_cache.clear()

    def close(self):
        self._conn.close()
