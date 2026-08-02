import sqlite3
import asyncio
import json
from pathlib import Path
import logging

logger = logging.getLogger(__name__)

DB_PATH = Path("storage/metadata.db")

def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS query_log (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              session_id TEXT, connection_id TEXT, user_id TEXT,
              question TEXT, sql TEXT, status TEXT,
              rows_returned INTEGER, result_rows TEXT,
              intent TEXT, operation TEXT, execution_time_ms REAL,
              timestamp TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_qlog_session ON query_log(session_id);
            CREATE INDEX IF NOT EXISTS idx_qlog_conn ON query_log(connection_id);

            CREATE TABLE IF NOT EXISTS glossary (
              connection_id TEXT, term TEXT, definition TEXT, created_at TEXT,
              PRIMARY KEY (connection_id, term)
            );
            CREATE TABLE IF NOT EXISTS dashboard_panels (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              connection_id TEXT, title TEXT, sql TEXT, chart_type TEXT, created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS dashboard_settings (
              connection_id TEXT PRIMARY KEY, theme TEXT, updated_at TEXT
            );

            -- ── Accuracy benchmark ────────────────────────────────────────────
            -- Question → expected result, per connection. The suite is scored by
            -- EXECUTION match (run both, compare result sets) rather than string
            -- equality, because many different SQL strings are equally correct.
            CREATE TABLE IF NOT EXISTS eval_cases (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              connection_id TEXT NOT NULL,
              question TEXT NOT NULL,
              expected_sql TEXT,          -- gold SQL; its RESULT is the thing compared
              expected_value TEXT,        -- optional literal answer for scalar questions
              tags TEXT,                  -- comma-separated, e.g. "metric,join"
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_eval_conn ON eval_cases(connection_id);

            CREATE TABLE IF NOT EXISTS eval_runs (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              connection_id TEXT NOT NULL,
              label TEXT,                 -- e.g. "baseline" / "with-metrics"
              total INTEGER, passed INTEGER, failed INTEGER, errored INTEGER,
              accuracy REAL,
              details TEXT,               -- JSON per-case outcomes
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_evalrun_conn ON eval_runs(connection_id);

            -- ── Certified metrics (semantic layer) ────────────────────────────
            -- A metric is an AUTHORITATIVE SQL expression for a business term, so
            -- "revenue" compiles to the same SQL every time instead of the model
            -- re-deriving it. grain/filters/synonyms capture the rules that silently
            -- produce wrong answers (fan-out double counting, forgotten exclusions).
            CREATE TABLE IF NOT EXISTS certified_metrics (
              connection_id TEXT NOT NULL,
              name TEXT NOT NULL,         -- canonical metric name, e.g. "revenue"
              sql_expr TEXT NOT NULL,     -- e.g. "SUM(o.amount)"
              base_table TEXT,            -- e.g. "orders o"
              joins TEXT,                 -- e.g. "JOIN customers c ON c.id = o.customer_id"
              filters TEXT,               -- e.g. "o.status <> 'refunded'"
              grain TEXT,                 -- e.g. "one row per order"
              synonyms TEXT,              -- comma-separated: "sales,turnover"
              description TEXT,
              updated_at TEXT NOT NULL,
              PRIMARY KEY (connection_id, name)
            );
        """)
        conn.commit()
    logger.info(f"Initialized metadata_store at {DB_PATH}")

async def log_query(connection_id: str, session_id: str, question: str, sql: str, status: str, 
                    rows_returned: int, result_rows: list, intent: str, operation: str, execution_time_ms: float, user_id: str = None):
    def _log():
        try:
            import datetime
            with sqlite3.connect(DB_PATH) as conn:
                conn.execute("""
                    INSERT INTO query_log (
                        session_id, connection_id, user_id, question, sql, status,
                        rows_returned, result_rows, intent, operation, execution_time_ms, timestamp
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    session_id, connection_id, user_id, question, sql, status,
                    rows_returned, json.dumps(result_rows) if result_rows is not None else None,
                    intent, operation, execution_time_ms, datetime.datetime.utcnow().isoformat()
                ))
                conn.commit()
        except Exception as e:
            logger.error(f"Failed to log query: {e}")
            
    await asyncio.to_thread(_log)

async def get_history(connection_id: str, limit: int = 50):
    def _get():
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM query_log WHERE connection_id = ? ORDER BY timestamp DESC LIMIT ?", 
                (connection_id, limit)
            ).fetchall()
            return [dict(r) for r in rows]
            
    return await asyncio.to_thread(_get)

async def get_query(query_id: int, connection_id: str):
    def _get():
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM query_log WHERE id = ? AND connection_id = ?", 
                (query_id, connection_id)
            ).fetchone()
            return dict(row) if row else None
            
    return await asyncio.to_thread(_get)

async def add_glossary_term(connection_id: str, term: str, definition: str):
    def _add():
        import datetime
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("""
                INSERT OR REPLACE INTO glossary (connection_id, term, definition, created_at)
                VALUES (?, ?, ?, ?)
            """, (connection_id, term, definition, datetime.datetime.utcnow().isoformat()))
            conn.commit()
    await asyncio.to_thread(_add)

async def get_glossary(connection_id: str):
    def _get():
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT term, definition FROM glossary WHERE connection_id = ?", (connection_id,)).fetchall()
            return {r["term"]: r["definition"] for r in rows}
    return await asyncio.to_thread(_get)

async def delete_glossary_term(connection_id: str, term: str):
    def _delete():
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("DELETE FROM glossary WHERE connection_id = ? AND term = ?", (connection_id, term))
            conn.commit()
    await asyncio.to_thread(_delete)

# ── Certified metrics (semantic layer) ───────────────────────────────────────

async def upsert_metric(connection_id: str, name: str, sql_expr: str, base_table: str = "",
                        joins: str = "", filters: str = "", grain: str = "",
                        synonyms: str = "", description: str = ""):
    def _up():
        import datetime
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("""
                INSERT OR REPLACE INTO certified_metrics
                  (connection_id, name, sql_expr, base_table, joins, filters, grain,
                   synonyms, description, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)
            """, (connection_id, name.strip().lower(), sql_expr, base_table, joins,
                  filters, grain, synonyms, description,
                  datetime.datetime.utcnow().isoformat()))
            conn.commit()
    await asyncio.to_thread(_up)


async def get_metrics(connection_id: str) -> list[dict]:
    def _get():
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM certified_metrics WHERE connection_id = ? ORDER BY name",
                (connection_id,)).fetchall()
            return [dict(r) for r in rows]
    return await asyncio.to_thread(_get)


async def delete_metric(connection_id: str, name: str):
    def _del():
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("DELETE FROM certified_metrics WHERE connection_id = ? AND name = ?",
                         (connection_id, name.strip().lower()))
            conn.commit()
    await asyncio.to_thread(_del)


# ── Accuracy benchmark ───────────────────────────────────────────────────────

async def add_eval_case(connection_id: str, question: str, expected_sql: str = "",
                        expected_value: str = "", tags: str = "") -> int:
    def _add():
        import datetime
        with sqlite3.connect(DB_PATH) as conn:
            cur = conn.execute("""
                INSERT INTO eval_cases (connection_id, question, expected_sql,
                                        expected_value, tags, created_at)
                VALUES (?,?,?,?,?,?)
            """, (connection_id, question, expected_sql, expected_value, tags,
                  datetime.datetime.utcnow().isoformat()))
            conn.commit()
            return cur.lastrowid
    return await asyncio.to_thread(_add)


async def get_eval_cases(connection_id: str) -> list[dict]:
    def _get():
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM eval_cases WHERE connection_id = ? ORDER BY id",
                (connection_id,)).fetchall()
            return [dict(r) for r in rows]
    return await asyncio.to_thread(_get)


async def delete_eval_case(case_id: int):
    def _del():
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("DELETE FROM eval_cases WHERE id = ?", (case_id,))
            conn.commit()
    await asyncio.to_thread(_del)


async def save_eval_run(connection_id: str, label: str, total: int, passed: int,
                        failed: int, errored: int, accuracy: float, details: list) -> int:
    def _save():
        import datetime
        with sqlite3.connect(DB_PATH) as conn:
            cur = conn.execute("""
                INSERT INTO eval_runs (connection_id, label, total, passed, failed,
                                       errored, accuracy, details, created_at)
                VALUES (?,?,?,?,?,?,?,?,?)
            """, (connection_id, label, total, passed, failed, errored, accuracy,
                  json.dumps(details)[:200000], datetime.datetime.utcnow().isoformat()))
            conn.commit()
            return cur.lastrowid
    return await asyncio.to_thread(_save)


async def get_eval_runs(connection_id: str, limit: int = 20) -> list[dict]:
    def _get():
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT id, connection_id, label, total, passed, failed, errored,
                       accuracy, created_at
                FROM eval_runs WHERE connection_id = ? ORDER BY id DESC LIMIT ?
            """, (connection_id, limit)).fetchall()
            return [dict(r) for r in rows]
    return await asyncio.to_thread(_get)


# Dashboard panels and settings can be implemented fully in Phase 3
