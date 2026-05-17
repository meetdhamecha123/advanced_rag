"""One-time migration: add new columns to chat_messages table."""
import sqlite3

conn = sqlite3.connect("/app/storage/metadata.db")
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
