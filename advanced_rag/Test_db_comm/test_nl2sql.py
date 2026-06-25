"""
test_nl2sql.py — run with:  pytest -v test_nl2sql.py

Covers:
  * SQL classification (DQL / DML / DDL / DCL / MULTI / EMPTY / CTE variants)
  * SQL extraction from DeepSeek-R1 <think> noise and ```sql fences
  * End-to-end DQL: immediate execution, no confirmation
  * End-to-end DML: awaiting_confirmation -> confirm -> executes -> DB actually changes
  * End-to-end DML cancel: DB unchanged
  * CRITICAL property: confirming does NOT re-run NL2SQL and does NOT re-fetch schema
  * DDL flow through confirmation
  * MULTI-statement rejection
  * SchemaCache TTL hit
  * Defensive imports resolved
  * MCP tool wrappers delegate correctly (skipped if fastmcp absent)
"""
import importlib
import pytest
from sqlalchemy import create_engine, text

from engine import (
    NL2SQLEngine, classify_sql, extract_sql, requires_confirmation,
    SchemaCache, add_messages, _MemorySaver,
)


# ----------------------------------------------------------------------------- fakes
class FakeResponse:
    def __init__(self, content):
        self.content = content


class FakeLLM:
    """Returns NL2SQL for generation prompts, a canned line for summary prompts. Counts calls."""
    def __init__(self, sql_map, think_noise=False):
        self.sql_map = sql_map
        self.think_noise = think_noise
        self.nl2sql_calls = 0
        self.summary_calls = 0

    def invoke(self, messages):
        text_blob = "\n".join(c for _, c in messages) if isinstance(messages[0], tuple) else str(messages)
        if "SQL engineer" in text_blob or "Return one SQL statement" in text_blob:
            self.nl2sql_calls += 1
            sql = "SELECT 1"
            for key, val in self.sql_map.items():
                if key in text_blob:
                    sql = val
                    break
            block = f"```sql\n{sql}\n```"
            if self.think_noise:
                block = f"<think>reasoning about which table to use...</think>\nHere you go:\n{block}"
            return FakeResponse(block)
        self.summary_calls += 1
        return FakeResponse("A concise natural-language answer.")


@pytest.fixture
def sqlite_engine():
    eng = create_engine("sqlite+pysqlite:///:memory:")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, active INTEGER)"))
        c.execute(text("INSERT INTO users (id, name, active) VALUES (1,'alice',1),(2,'bob',0),(3,'cara',1)"))
    return eng


def make_engine(sqlite_engine, sql_map, think_noise=False, summarize=True):
    llm = FakeLLM(sql_map, think_noise=think_noise)
    eng = NL2SQLEngine(db_engine=sqlite_engine, llm=llm, summarize=summarize)
    return eng, llm


# ------------------------------------------------------------------ classification
@pytest.mark.parametrize("sql,expected", [
    ("SELECT * FROM users", "DQL"),
    ("  select 1 ", "DQL"),
    ("SHOW TABLES", "DQL"),
    ("DESCRIBE users", "DQL"),
    ("EXPLAIN SELECT * FROM users", "DQL"),
    ("WITH t AS (SELECT 1) SELECT * FROM t", "DQL"),
    ("INSERT INTO users (name) VALUES ('x')", "DML"),
    ("UPDATE users SET active=1 WHERE id=2", "DML"),
    ("DELETE FROM users WHERE id=2", "DML"),
    ("REPLACE INTO users (id,name) VALUES (1,'z')", "DML"),
    ("CREATE TABLE t (a INT)", "DDL"),
    ("ALTER TABLE users ADD COLUMN age INT", "DDL"),
    ("DROP TABLE users", "DDL"),
    ("TRUNCATE TABLE users", "DDL"),
    ("GRANT SELECT ON db.* TO 'u'@'%'", "DCL"),
    ("WITH d AS (SELECT id FROM users) DELETE FROM users WHERE id IN (SELECT id FROM d)", "DML"),
    ("", "EMPTY"),
    ("   ", "EMPTY"),
    ("SELECT 1; SELECT 2", "MULTI"),
    ("DELETE FROM users; DROP TABLE users", "MULTI"),
])
def test_classify(sql, expected):
    assert classify_sql(sql) == expected


def test_requires_confirmation():
    assert requires_confirmation("DQL") is False
    for op in ("DML", "DDL", "DCL", "TCL", "UNKNOWN"):
        assert requires_confirmation(op) is True


# --------------------------------------------------------------------- extraction
def test_extract_strips_think_and_takes_fence():
    raw = "<think>I will join users and orders.</think>\nFinal:\n```sql\nSELECT * FROM users\n```"
    assert extract_sql(raw) == "SELECT * FROM users"


def test_extract_bare_statement():
    assert extract_sql("DELETE FROM users WHERE id = 2;") == "DELETE FROM users WHERE id = 2"


def test_extract_picks_last_fence():
    raw = "```sql\nSELECT 1\n```\nbut actually:\n```sql\nSELECT 2\n```"
    assert extract_sql(raw) == "SELECT 2"


def test_extract_empty():
    assert extract_sql("") == ""
    assert extract_sql("<think>no idea</think>") == ""


# ----------------------------------------------------------------- DQL end-to-end
def test_dql_executes_immediately(sqlite_engine):
    eng, llm = make_engine(sqlite_engine, {"active users": "SELECT name FROM users WHERE active = 1"})
    res = eng.process("show me the active users")
    assert res["status"] == "completed"
    assert res["operation"] == "DQL"
    assert {r["name"] for r in res["rows"]} == {"alice", "cara"}
    assert llm.nl2sql_calls == 1
    assert res["answer"]  # summary produced


def test_dql_with_think_noise(sqlite_engine):
    eng, _ = make_engine(sqlite_engine,
                         {"count": "SELECT COUNT(*) AS n FROM users"}, think_noise=True)
    res = eng.process("count the rows")
    assert res["status"] == "completed"
    assert res["rows"][0]["n"] == 3


# ------------------------------------------------------- DML confirm / cancel flow
def test_dml_awaits_then_confirms_and_changes_db(sqlite_engine):
    eng, llm = make_engine(sqlite_engine,
                           {"delete bob": "DELETE FROM users WHERE name = 'bob'"})
    res = eng.process("please delete bob")
    assert res["status"] == "awaiting_confirmation"
    assert res["operation"] == "DML"
    assert "DELETE" in res["sql"].upper()
    assert res["buttons"] == ["confirm", "cancel"]

    before = llm.nl2sql_calls
    final = eng.confirm(res["thread_id"], approve=True)
    assert final["status"] == "completed"

    # DB actually changed
    with sqlite_engine.connect() as c:
        remaining = [r[0] for r in c.execute(text("SELECT name FROM users")).fetchall()]
    assert "bob" not in remaining and len(remaining) == 2

    # CRITICAL: confirming did NOT regenerate SQL
    assert llm.nl2sql_calls == before


def test_dml_cancel_leaves_db_unchanged(sqlite_engine):
    eng, _ = make_engine(sqlite_engine,
                         {"delete bob": "DELETE FROM users WHERE name = 'bob'"})
    res = eng.process("please delete bob")
    assert res["status"] == "awaiting_confirmation"
    final = eng.confirm(res["thread_id"], approve=False)
    assert final["status"] == "cancelled"
    with sqlite_engine.connect() as c:
        names = {r[0] for r in c.execute(text("SELECT name FROM users")).fetchall()}
    assert names == {"alice", "bob", "cara"}


def test_confirm_does_not_refetch_schema(sqlite_engine, monkeypatch):
    eng, _ = make_engine(sqlite_engine,
                         {"deactivate": "UPDATE users SET active = 0 WHERE active = 1"})
    calls = {"n": 0}
    real = eng.get_schema

    def counting(*a, **k):
        calls["n"] += 1
        return real(*a, **k)

    monkeypatch.setattr(eng, "get_schema", counting)
    res = eng.process("deactivate everyone")          # schema fetched here (1)
    assert res["status"] == "awaiting_confirmation"
    eng.confirm(res["thread_id"], approve=True)        # must NOT fetch schema again
    assert calls["n"] == 1


# ------------------------------------------------------------------- DDL through confirm
def test_ddl_confirm_creates_table(sqlite_engine):
    eng, _ = make_engine(sqlite_engine,
                         {"new table": "CREATE TABLE logs (id INTEGER PRIMARY KEY, msg TEXT)"})
    res = eng.process("make a new table called logs")
    assert res["status"] == "awaiting_confirmation"
    assert res["operation"] == "DDL"
    final = eng.confirm(res["thread_id"], approve=True)
    assert final["status"] == "completed"
    from sqlalchemy import inspect as sa_inspect
    assert "logs" in sa_inspect(sqlite_engine).get_table_names()


# --------------------------------------------------------------------- safety: multi
def test_multi_statement_rejected(sqlite_engine):
    eng, _ = make_engine(sqlite_engine,
                         {"sneaky": "SELECT 1; DROP TABLE users"})
    res = eng.process("sneaky request")
    assert res["status"] == "error"
    assert "multiple statements" in (res["error"] or "").lower()


# --------------------------------------------------------------------- schema cache
def test_schema_cache_hits():
    calls = {"n": 0}

    def loader():
        calls["n"] += 1
        return "TABLE t (a INT);"

    cache = SchemaCache(ttl_seconds=300)
    assert cache.get(loader) == "TABLE t (a INT);"
    assert cache.get(loader) == "TABLE t (a INT);"
    assert calls["n"] == 1
    cache.invalidate()
    cache.get(loader)
    assert calls["n"] == 2


# ------------------------------------------------------------ defensive imports
def test_defensive_imports_resolved():
    assert add_messages is not None
    assert _MemorySaver is not None


# ----------------------------------------------------------------- MCP wrappers
def test_mcp_wrappers_delegate(monkeypatch):
    pytest.importorskip("fastmcp")
    import mcp_server

    class FakeEngine:
        def process(self, q):
            return {"status": "awaiting_confirmation", "sql": "DELETE FROM users", "thread_id": "T1"}
        def confirm(self, tid, approve):
            return {"status": "completed" if approve else "cancelled", "thread_id": tid}
        def get_schema(self, force_refresh=False):
            return "TABLE users (id INT);"

    monkeypatch.setattr(mcp_server, "get_engine", lambda: FakeEngine())
    assert mcp_server._ask_database("delete all")["status"] == "awaiting_confirmation"
    assert mcp_server._confirm_execution("T1")["status"] == "completed"
    assert mcp_server._cancel_execution("T1")["status"] == "cancelled"
    assert "users" in mcp_server._get_schema()


# =====================================================================================
# Multi-backend connection layer (added)
# =====================================================================================
import os
import tempfile
from sqlalchemy.engine import URL
from connection import (
    make_db_url, normalize_dialect, engine_from_sqlite_file, load_sql_script,
    looks_like_sqlite_file, looks_like_sql_script,
)
from engine import build_system_prompt


@pytest.mark.parametrize("alias,expected", [
    ("mysql", "mysql"), ("mariadb", "mysql"),
    ("postgres", "postgresql"), ("postgresql", "postgresql"), ("psql", "postgresql"),
    ("mssql", "mssql"), ("sqlserver", "mssql"), ("sql_server", "mssql"),
    ("sqlite", "sqlite"), ("sqlite3", "sqlite"),
])
def test_normalize_dialect(alias, expected):
    assert normalize_dialect(alias) == expected


def test_normalize_dialect_rejects_unknown():
    with pytest.raises(ValueError):
        normalize_dialect("oracle-ish")


def test_make_db_url_mysql():
    url = make_db_url("mysql", host="db.example.com", username="u", password="p@ss:w/rd",
                      database="sales")
    assert url.get_backend_name() == "mysql"
    assert url.get_driver_name() == "pymysql"
    assert url.host == "db.example.com" and url.port == 3306
    assert url.database == "sales"
    # special characters round-trip safely (no manual escaping)
    assert url.password == "p@ss:w/rd"


def test_make_db_url_postgres_default_and_override():
    u1 = make_db_url("postgres", host="h", username="u", password="p", database="d")
    assert u1.drivername == "postgresql+psycopg2" and u1.port == 5432
    u2 = make_db_url("postgresql", host="h", username="u", password="p", database="d",
                     driver="psycopg")
    assert u2.drivername == "postgresql+psycopg"


def test_make_db_url_mssql_pyodbc_defaults():
    url = make_db_url("mssql", host="h", username="sa", password="pw", database="d")
    assert url.drivername == "mssql+pyodbc" and url.port == 1433
    q = dict(url.query)
    assert "ODBC Driver" in q.get("driver", "")
    assert q.get("TrustServerCertificate") == "yes"


def test_make_db_url_sqlite():
    url = make_db_url("sqlite", database="/tmp/data.db")
    assert url.get_backend_name() == "sqlite"
    assert url.database == "/tmp/data.db"


def test_path_sniffers():
    assert looks_like_sqlite_file("foo.db")
    assert looks_like_sqlite_file("FOO.SQLITE3")
    assert not looks_like_sqlite_file("foo.sql")
    assert looks_like_sql_script("dump.sql")
    assert not looks_like_sql_script("foo.db")


def test_engine_from_sqlite_file_roundtrip():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "store.db")
        eng = engine_from_sqlite_file(path)
        from sqlalchemy import text
        with eng.begin() as c:
            c.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)"))
            c.execute(text("INSERT INTO items (name) VALUES ('widget')"))
        assert os.path.exists(path)
        # NL2SQLEngine can open the file and query it
        fake = FakeLLM({"all items": "SELECT name FROM items"})
        engine = NL2SQLEngine(db_engine=eng, llm=fake)
        assert engine.dialect_name == "sqlite"
        res = engine.process("show all items")
        assert res["status"] == "completed"
        assert res["rows"][0]["name"] == "widget"
        # Release the file handle so Windows can clean up the TemporaryDirectory.
        eng.dispose()


def test_from_sql_script_loads_into_memory():
    script = """
    CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT, country TEXT);
    INSERT INTO customers (name, country) VALUES ('Acme','IN'), ('Globex','US'), ('Initech','IN');
    """
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "dump.sql")
        with open(path, "w") as f:
            f.write(script)
        eng, report = NL2SQLEngine.from_sql_script(
            path, llm=FakeLLM({"indian customers": "SELECT name FROM customers WHERE country = 'IN'"})
        )
        assert report.statements_total == 2 and report.ok
        res = eng.process("list the indian customers")
        assert res["status"] == "completed"
        assert {r["name"] for r in res["rows"]} == {"Acme", "Initech"}


def test_from_sql_script_lenient_collects_errors():
    # a statement the target SQLite cannot run is recorded, not fatal
    script = (
        "CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT);\n"
        "INSERT INTO t (v) VALUES ('ok');\n"
        "CREATE FULLTEXT INDEX ftx ON t (v);\n"   # not valid in SQLite
    )
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "mixed.sql")
        with open(path, "w") as f:
            f.write(script)
        eng, report = NL2SQLEngine.from_sql_script(path, llm=FakeLLM({"rows": "SELECT v FROM t"}))
        assert report.statements_total == 3
        assert report.statements_ok == 2
        assert len(report.errors) == 1
        res = eng.process("show rows")
        assert res["rows"][0]["v"] == "ok"


def test_open_dispatch():
    # URL string -> from_url path (sqlite memory URL)
    eng = NL2SQLEngine.open("sqlite+pysqlite:///:memory:", llm=FakeLLM({}))
    assert eng.dialect_name == "sqlite"
    with pytest.raises(ValueError):
        NL2SQLEngine.open("not_a_known_source", llm=FakeLLM({}))


@pytest.mark.parametrize("dialect,needle", [
    ("mysql", "backticks"),
    ("postgresql", "ILIKE"),
    ("mssql", "TOP"),
    ("sqlite", "strftime"),
])
def test_system_prompt_is_dialect_specific(dialect, needle):
    prompt = build_system_prompt(dialect)
    assert needle in prompt


def test_engine_uses_dialect_specific_prompt():
    fake = FakeLLM({"x": "SELECT 1 AS x"})
    eng = NL2SQLEngine(db_engine=create_engine("sqlite+pysqlite:///:memory:"), llm=fake)
    eng.process("give me x")
    # the system prompt actually sent to the LLM was the sqlite-flavoured one
    assert "SQLite" in eng.system_prompt