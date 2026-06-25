"""
test_app.py — run with:  pytest -v test_app.py

Regression tests for the SSE streaming endpoint, focused on the failure that froze the
UI: when a query fails to execute (e.g. the LLM references a column that doesn't exist),
the stream must surface an `error` event instead of stalling on "Executing query…".
Also covers the JSON serializer that keeps DB types (datetime/Decimal/bytes) from
crashing the stream.
"""
import datetime
import decimal
import importlib.util
import pathlib

from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from engine import NL2SQLEngine

# Load the LOCAL app.py by path. Under pytest's rootdir the bare name "app" resolves to
# the sibling advanced_rag/app package, so we import this project's app.py explicitly.
_spec = importlib.util.spec_from_file_location("nexus_app", pathlib.Path(__file__).with_name("app.py"))
app_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(app_module)
fastapi_app = app_module.app
_json_default = app_module._json_default


class _Resp:
    def __init__(self, content):
        self.content = content


class _LLM:
    """Returns a fixed SQL for generation prompts, a canned line otherwise. No Bedrock."""
    def __init__(self, sql):
        self._sql = sql

    def invoke(self, messages):
        blob = "\n".join(c for _, c in messages) if isinstance(messages[0], tuple) else str(messages)
        if "SQL engineer" in blob or "Return one SQL statement" in blob:
            return _Resp(f"```sql\n{self._sql}\n```")
        return _Resp("A concise answer.")


def _make_engine(sql):
    # StaticPool + check_same_thread=False so the single in-memory DB is shared with the
    # SSE worker thread (the app runs graph.stream off the event loop). Real uploads are
    # file-based and don't need this.
    eng = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with eng.begin() as c:
        c.execute(text("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT)"))
        c.execute(text("INSERT INTO t (name) VALUES ('a'),('b')"))
    return NL2SQLEngine(db_engine=eng, llm=_LLM(sql))


# --------------------------------------------------------------- JSON serializer
def test_json_default_handles_db_types():
    assert _json_default(datetime.date(2024, 1, 2)) == "2024-01-02"
    assert _json_default(datetime.datetime(2024, 1, 2, 3, 4, 5)).startswith("2024-01-02T03:04:05")
    assert _json_default(decimal.Decimal("1.50")) == 1.5
    assert _json_default(b"hello") == "hello"
    assert _json_default(b"\xff\xfe") == "fffe"  # non-utf8 bytes -> hex, never crashes


# --------------------------------------------------------------- SSE behaviour
def test_stream_surfaces_execution_error_instead_of_freezing():
    sid = "sess-error"
    app_module.engines[sid] = _make_engine("SELECT nope FROM t")  # column doesn't exist
    try:
        client = TestClient(fastapi_app)
        body = client.get("/api/chat/stream", params={"question": "x", "session_id": sid}).text
        assert "event: error" in body          # the failure is reported...
        assert "event: done" in body           # ...and the stream still closes cleanly
    finally:
        app_module.engines.pop(sid, None)


def test_stream_returns_result_and_chart_on_success():
    sid = "sess-ok"
    app_module.engines[sid] = _make_engine("SELECT name FROM t")
    try:
        client = TestClient(fastapi_app)
        body = client.get("/api/chat/stream", params={"question": "show names as a chart", "session_id": sid}).text
        assert "event: result" in body
        assert "event: done" in body
        assert "event: error" not in body
    finally:
        app_module.engines.pop(sid, None)


def test_stream_unknown_session_returns_400():
    client = TestClient(fastapi_app)
    r = client.get("/api/chat/stream", params={"question": "x", "session_id": "missing"})
    assert r.status_code == 400
