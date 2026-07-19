"""One-time migration: add new columns to chat_messages table.

Works both locally (venv) and inside Docker by resolving the DB path from
app settings (falls back to the Docker container path if settings can't load).
Run:  python migrate_chat_db.py
"""
import sqlite3


def _resolve_db_path() -> str:
    try:
        from app.config.settings import get_settings
        url = get_settings().database_url  # e.g. sqlite+aiosqlite:///E:/.../metadata.db
        return url.split(":///", 1)[1]
    except Exception:
        # Fallback to the in-container path
        return "/app/storage/metadata.db"


db_path = _resolve_db_path()
print("Using DB:", db_path)

conn = sqlite3.connect(db_path)
c = conn.cursor()

c.execute("PRAGMA table_info(chat_messages)")
existing = {row[1] for row in c.fetchall()}
print("Existing columns:", existing)

new_cols = [
    ("confidence_score", "REAL"),
    ("confidence_level", "VARCHAR(16)"),
    ("hallucination_risk", "VARCHAR(16)"),
    ("confidence_reason", "TEXT"),
    ("thinking_steps_json", "TEXT"),
]
for col, dtype in new_cols:
    if col not in existing:
        c.execute(f"ALTER TABLE chat_messages ADD COLUMN {col} {dtype}")
        print(f"  Added: {col}")
    else:
        print(f"  Already exists: {col}")

conn.commit()
conn.close()
print("Migration done!")
