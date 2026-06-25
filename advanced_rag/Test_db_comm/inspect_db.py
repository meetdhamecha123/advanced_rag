"""Quick MySQL schema dump (tables, columns, foreign keys).

MySQL-specific (uses SHOW TABLES / DESCRIBE / INFORMATION_SCHEMA). For a
dialect-agnostic schema view use engine.get_schema() from the NL2SQL engine.

Usage:  python inspect_db.py [SQLALCHEMY_URL]   (falls back to DATABASE_URL)
"""
import os
import sys

from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()

# Read the target DB from the environment (or pass a SQLAlchemy URL as argv[1]).
# Never hardcode credentials in source.
db_url = sys.argv[1] if len(sys.argv) > 1 else os.getenv("DATABASE_URL")
if not db_url:
    sys.exit("Set DATABASE_URL (or pass a SQLAlchemy URL as the first argument).")

engine = create_engine(db_url)

with engine.connect() as conn:
    print("=== TABLES ===")
    tables = [r[0] for r in conn.execute(text("SHOW TABLES"))]
    for t in tables:
        print(f"  - {t}")

    print()
    for t in tables:
        print(f"=== {t} COLUMNS ===")
        for col in conn.execute(text(f"DESCRIBE `{t}`")):
            flags = ""
            if col[3] == 'PRI': flags = " [PK]"
            elif col[3] == 'MUL': flags = " [FK/INDEX]"
            elif col[3] == 'UNI': flags = " [UNIQUE]"
            print(f"  {col[0]} ({col[1]}){flags}")

    print()
    print("=== FOREIGN KEYS ===")
    fk_sql = text("""
        SELECT
            TABLE_NAME,
            COLUMN_NAME,
            CONSTRAINT_NAME,
            REFERENCED_TABLE_NAME,
            REFERENCED_COLUMN_NAME
        FROM
            INFORMATION_SCHEMA.KEY_COLUMN_USAGE
        WHERE
            REFERENCED_TABLE_SCHEMA = :schema
        ORDER BY TABLE_NAME
    """)
    rows = list(conn.execute(fk_sql, {"schema": engine.url.database}))
    if rows:
        for r in rows:
            print(f"  {r[0]}.{r[1]} -> {r[3]}.{r[4]}  (constraint: {r[2]})")
    else:
        print("  NO foreign key constraints found!")
