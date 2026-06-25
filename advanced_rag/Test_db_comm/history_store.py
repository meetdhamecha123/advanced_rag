"""
history_store.py
================
Persistent, SQLite-backed log of every query a session runs. This is the app's OWN
metadata database (storage/metadata.db) - completely separate from whatever database the
user connects to. It powers the Query History panel (GET /api/history) and is the
foundation other features (audit logging, export) build on.

Schema (query_log):
    id             INTEGER PK
    session_id     TEXT     - which chat session ran it
    question       TEXT     - the natural-language question
    sql            TEXT     - the generated SQL (may be empty if generation failed)
    status         TEXT     - completed / error / cancelled / awaiting_confirmation
    rows_returned  INTEGER  - row count for reads / rows affected for writes
    timestamp      TEXT     - ISO-8601 UTC
"""
from __future__ import annotations

import json
import sqlite3
import datetime
from pathlib import Path
from threading import Lock

DB_PATH = Path(__file__).parent / "storage" / "metadata.db"

# sqlite3 connections aren't safe to share across threads; we open one per call and
# serialise writes with a process-wide lock (the app is single-process, low write volume).
_write_lock = Lock()


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create the storage dir + query_log table if they don't exist. Safe to call repeatedly."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS query_log (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id    TEXT    NOT NULL,
                question      TEXT,
                sql           TEXT,
                status        TEXT,
                rows_returned INTEGER,
                result_rows   TEXT,
                timestamp     TEXT    NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_query_log_session ON query_log(session_id)"
        )
        # Migration: add result_rows to pre-existing tables that don't have it yet.
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(query_log)")}
        if "result_rows" not in cols:
            conn.execute("ALTER TABLE query_log ADD COLUMN result_rows TEXT")

        # Saved connections: lets users reconnect after a restart without re-uploading /
        # re-entering credentials. session_id is the stable key (so History reattaches too).
        #   kind   = 'sqlite_file' | 'url'
        #   source = absolute file path, or the connection URL (encrypted when possible)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS connections (
                session_id   TEXT PRIMARY KEY,
                name         TEXT,
                kind         TEXT,
                source       TEXT,
                encrypted    INTEGER DEFAULT 0,
                created_at   TEXT,
                last_used_at TEXT
            )
            """
        )

        # Business glossary / semantic layer: per-connection term -> definition pairs that
        # get injected into the NL2SQL prompt when the term appears in a question.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS glossary (
                session_id TEXT,
                term       TEXT,
                definition TEXT,
                created_at TEXT,
                PRIMARY KEY (session_id, term)
            )
            """
        )

        # Dashboard panels (pinned/generated charts) + per-connection theme.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS dashboard_panels (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                title      TEXT,
                sql        TEXT,
                chart_type TEXT,
                created_at TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS dashboard_settings (
                session_id TEXT PRIMARY KEY,
                theme      TEXT,
                updated_at TEXT
            )
            """
        )


def log_query(
    session_id: str,
    question: str,
    sql: str,
    status: str,
    rows_returned: int | None = None,
    rows: list | None = None,
) -> int | None:
    """
    Insert one query record and return its id. Best-effort: logging must never break a
    chat response. `rows` (the actual result data) is snapshotted as JSON so the query can
    later be re-exported to CSV/XLSX. default=str keeps non-JSON values (datetime/Decimal/
    bytes) serialisable.
    """
    if not session_id:
        return None
    ts = datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        result_rows = json.dumps(rows, default=str) if rows else None
    except Exception:
        result_rows = None
    try:
        with _write_lock, _connect() as conn:
            cur = conn.execute(
                "INSERT INTO query_log "
                "(session_id, question, sql, status, rows_returned, result_rows, timestamp) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (session_id, question, sql or "", status, rows_returned, result_rows, ts),
            )
            return cur.lastrowid
    except Exception:
        return None  # never propagate a logging failure into the request path


def get_query(query_id: int, session_id: str | None = None) -> dict | None:
    """
    Fetch a single query record by id (with its parsed result rows) for export. If
    `session_id` is given, the record must belong to it (tenant isolation).
    """
    with _connect() as conn:
        row = conn.execute(
            "SELECT id, session_id, question, sql, status, rows_returned, result_rows, "
            "timestamp FROM query_log WHERE id = ?",
            (query_id,),
        ).fetchone()
    if row is None:
        return None
    rec = dict(row)
    if session_id is not None and rec.get("session_id") != session_id:
        return None
    raw = rec.pop("result_rows", None)
    try:
        rec["rows"] = json.loads(raw) if raw else []
    except Exception:
        rec["rows"] = []
    return rec


# --------------------------------------------------------------------------------------
# Saved connections (with credential encryption for URLs)
# --------------------------------------------------------------------------------------
_KEY_PATH = DB_PATH.parent / ".conn_key"


def _cipher():
    """Return a Fernet cipher (key auto-generated + persisted once), or None if unavailable."""
    try:
        from cryptography.fernet import Fernet
    except Exception:
        return None
    try:
        if _KEY_PATH.exists():
            key = _KEY_PATH.read_bytes()
        else:
            key = Fernet.generate_key()
            _KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
            _KEY_PATH.write_bytes(key)
        return Fernet(key)
    except Exception:
        return None


def _encrypt(text: str) -> tuple[str, bool]:
    c = _cipher()
    if not c:
        return text, False
    try:
        return c.encrypt(text.encode()).decode(), True
    except Exception:
        return text, False


def _decrypt(text: str, encrypted: bool) -> str:
    if not encrypted:
        return text
    c = _cipher()
    if not c:
        return text
    try:
        return c.decrypt(text.encode()).decode()
    except Exception:
        return text


def save_connection(session_id: str, name: str, kind: str, source: str) -> None:
    """Persist (or refresh) a connection. URL sources are encrypted at rest when possible."""
    if not session_id:
        return
    enc_flag = 0
    stored = source
    if kind == "url":
        stored, ok = _encrypt(source)
        enc_flag = 1 if ok else 0
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        with _write_lock, _connect() as conn:
            conn.execute(
                "INSERT INTO connections (session_id, name, kind, source, encrypted, created_at, last_used_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(session_id) DO UPDATE SET "
                "name=excluded.name, kind=excluded.kind, source=excluded.source, "
                "encrypted=excluded.encrypted, last_used_at=excluded.last_used_at",
                (session_id, name, kind, stored, enc_flag, now, now),
            )
    except Exception:
        pass


def list_connections() -> list[dict]:
    """All saved connections, most-recently-used first (no secrets in the response)."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT session_id, name, kind, created_at, last_used_at "
            "FROM connections ORDER BY last_used_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def get_connection(session_id: str) -> dict | None:
    """Full record incl. the decrypted source, for re-creating the engine."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT session_id, name, kind, source, encrypted, created_at, last_used_at "
            "FROM connections WHERE session_id = ?",
            (session_id,),
        ).fetchone()
    if row is None:
        return None
    rec = dict(row)
    rec["source"] = _decrypt(rec["source"], bool(rec.get("encrypted")))
    return rec


def touch_connection(session_id: str) -> None:
    """Mark a connection as just used (bumps it to the top of the list)."""
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        with _write_lock, _connect() as conn:
            conn.execute("UPDATE connections SET last_used_at = ? WHERE session_id = ?",
                         (now, session_id))
    except Exception:
        pass


def delete_connection(session_id: str) -> None:
    try:
        with _write_lock, _connect() as conn:
            conn.execute("DELETE FROM connections WHERE session_id = ?", (session_id,))
    except Exception:
        pass


# --------------------------------------------------------------------------------------
# Business glossary (semantic layer)
# --------------------------------------------------------------------------------------
def save_glossary_term(session_id: str, term: str, definition: str) -> None:
    if not session_id or not term:
        return
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        with _write_lock, _connect() as conn:
            conn.execute(
                "INSERT INTO glossary (session_id, term, definition, created_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(session_id, term) DO UPDATE SET definition=excluded.definition",
                (session_id, term, definition, now),
            )
    except Exception:
        pass


def get_glossary(session_id: str) -> list[dict]:
    if not session_id:
        return []
    with _connect() as conn:
        rows = conn.execute(
            "SELECT term, definition FROM glossary WHERE session_id = ? ORDER BY term",
            (session_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def delete_glossary_term(session_id: str, term: str) -> None:
    try:
        with _write_lock, _connect() as conn:
            conn.execute("DELETE FROM glossary WHERE session_id = ? AND term = ?",
                         (session_id, term))
    except Exception:
        pass


# --------------------------------------------------------------------------------------
# Dashboard panels + theme
# --------------------------------------------------------------------------------------
DEFAULT_THEME = "aurora"


def add_panel(session_id: str, title: str, sql: str, chart_type: str) -> int | None:
    if not session_id:
        return None
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        with _write_lock, _connect() as conn:
            cur = conn.execute(
                "INSERT INTO dashboard_panels (session_id, title, sql, chart_type, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (session_id, title, sql, chart_type, now),
            )
            return cur.lastrowid
    except Exception:
        return None


def list_panels(session_id: str) -> list[dict]:
    if not session_id:
        return []
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, title, sql, chart_type, created_at FROM dashboard_panels "
            "WHERE session_id = ? ORDER BY id",
            (session_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_panel(session_id: str, panel_id: int) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT id, title, sql, chart_type FROM dashboard_panels "
            "WHERE session_id = ? AND id = ?",
            (session_id, panel_id),
        ).fetchone()
    return dict(row) if row else None


def delete_panel(session_id: str, panel_id: int) -> None:
    try:
        with _write_lock, _connect() as conn:
            conn.execute("DELETE FROM dashboard_panels WHERE session_id = ? AND id = ?",
                         (session_id, panel_id))
    except Exception:
        pass


def clear_panels(session_id: str) -> None:
    try:
        with _write_lock, _connect() as conn:
            conn.execute("DELETE FROM dashboard_panels WHERE session_id = ?", (session_id,))
    except Exception:
        pass


def get_dashboard_settings(session_id: str) -> dict:
    with _connect() as conn:
        row = conn.execute(
            "SELECT theme FROM dashboard_settings WHERE session_id = ?", (session_id,)
        ).fetchone()
    return {"theme": (row["theme"] if row and row["theme"] else DEFAULT_THEME)}


def set_dashboard_theme(session_id: str, theme: str) -> None:
    if not session_id:
        return
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        with _write_lock, _connect() as conn:
            conn.execute(
                "INSERT INTO dashboard_settings (session_id, theme, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(session_id) DO UPDATE SET theme=excluded.theme, updated_at=excluded.updated_at",
                (session_id, theme, now),
            )
    except Exception:
        pass


def get_history(session_id: str, limit: int = 100) -> list[dict]:
    """Return a session's queries, newest first."""
    if not session_id:
        return []
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, question, sql, status, rows_returned, timestamp "
            "FROM query_log WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]
