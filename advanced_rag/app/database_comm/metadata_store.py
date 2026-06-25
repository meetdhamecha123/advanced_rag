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

# Dashboard panels and settings can be implemented fully in Phase 3
