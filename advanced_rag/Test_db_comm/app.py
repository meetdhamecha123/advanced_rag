import os
import io
import re
import csv
import json
import uuid
import asyncio
import datetime
import decimal
from pathlib import Path
from fastapi import FastAPI, File, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from dotenv import load_dotenv

from engine import NL2SQLEngine, detect_locate_intent
import history_store

load_dotenv()

# Initialise the app's own metadata DB (query history / audit log).
history_store.init_db()

# AWS / Bedrock config — read from .env (only used for the LLM, not the DB)
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
MODEL_ID = os.getenv("BEDROCK_MODEL_ID", "us.deepseek.r1-v1:0")

def _json_default(o):
    """JSON fallback for DB values that aren't natively serializable."""
    if isinstance(o, (datetime.datetime, datetime.date, datetime.time)):
        return o.isoformat()
    if isinstance(o, decimal.Decimal):
        return float(o)
    if isinstance(o, (bytes, bytearray, memoryview)):
        b = bytes(o)
        try:
            return b.decode("utf-8")
        except UnicodeDecodeError:
            return b.hex()
    return str(o)


app = FastAPI(title="NexusDB Chat")

# Mount static files for HTML/JS/CSS
app.mount("/static", StaticFiles(directory="static"), name="static")

# In-memory storage for active engines (keyed by session_id)
# In production, you would use a proper session manager or cache.
engines = {}

# Uploaded SQLite files are kept under one app-owned directory and tracked per
# session so they can be cleaned up instead of leaking into the OS temp dir.
UPLOAD_DIR = Path(__file__).parent / "storage" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
session_files: dict[str, str] = {}

# Multi-turn conversation memory, keyed by session_id. Each entry is a list of
# {"question", "sql", "answer"} turns; the engine injects the last few into the prompt
# so follow-ups ("sort those by date") resolve against the prior turn.
MAX_HISTORY_TURNS = 20  # cap stored turns (the prompt only uses the last 5)
session_history: dict[str, list[dict]] = {}

# Pending write confirmations: thread_id -> {session_id, question, sql}. Lets the
# /confirm endpoint record the turn into history once the user approves/cancels.
pending_turns: dict[str, dict] = {}


def _record_turn(session_id: str, question: str, sql: str, answer: str) -> None:
    """Append a completed turn to a session's conversation history (bounded)."""
    if not session_id:
        return
    hist = session_history.setdefault(session_id, [])
    hist.append({"question": question, "sql": sql or "", "answer": answer or ""})
    if len(hist) > MAX_HISTORY_TURNS:
        del hist[:-MAX_HISTORY_TURNS]


def _deactivate_session(session_id: str) -> None:
    """Drop the in-memory engine for a session but KEEP its saved file/connection/history,
    so it can be reactivated later. Used by 'disconnect'."""
    engine = engines.pop(session_id, None)
    if engine is not None:
        try:
            engine.db.dispose()
        except Exception:
            pass
    session_files.pop(session_id, None)        # mapping only; file stays on disk
    session_history.pop(session_id, None)       # ephemeral prompt memory
    for tid in [t for t, v in pending_turns.items() if v.get("session_id") == session_id]:
        pending_turns.pop(tid, None)


def _activate_connection(session_id: str):
    """Re-create (or return) the engine for a saved connection. Raises on failure."""
    if session_id in engines:
        history_store.touch_connection(session_id)
        return engines[session_id]
    rec = history_store.get_connection(session_id)
    if not rec:
        raise ValueError("Saved connection not found.")
    kind, source = rec.get("kind"), rec.get("source")
    if kind == "sqlite_file":
        if not source or not os.path.exists(source):
            raise FileNotFoundError("The saved database file is missing from storage.")
        engine = NL2SQLEngine.from_sqlite_file(source, model_id=MODEL_ID, region_name=AWS_REGION)
        session_files[session_id] = source
    elif kind == "url":
        engine = NL2SQLEngine.open(source, model_id=MODEL_ID, region_name=AWS_REGION)
    else:
        raise ValueError(f"Unknown connection kind: {kind!r}")
    engines[session_id] = engine
    history_store.touch_connection(session_id)
    return engine


def _release_session(session_id: str) -> None:
    """Dispose the engine and best-effort delete the backing upload for a session."""
    engine = engines.pop(session_id, None)
    if engine is not None:
        try:
            engine.db.dispose()
        except Exception:
            pass
    session_history.pop(session_id, None)
    # Drop any pending confirmations belonging to this session.
    for tid in [t for t, v in pending_turns.items() if v.get("session_id") == session_id]:
        pending_turns.pop(tid, None)
    path = session_files.pop(session_id, None)
    if path:
        try:
            os.remove(path)
        except OSError:
            pass  # file may still be locked (Windows) or already gone

class ConnectUrlRequest(BaseModel):
    url: str

class ChatRequest(BaseModel):
    question: str
    session_id: str

class RephraseRequest(BaseModel):
    question: str
    session_id: str

class GlossaryRequest(BaseModel):
    session_id: str
    term: str
    definition: str

class DashboardPinRequest(BaseModel):
    session_id: str
    title: str
    sql: str
    chart_type: str | None = None

class DashboardThemeRequest(BaseModel):
    session_id: str
    theme: str

class DashboardPromptRequest(BaseModel):
    session_id: str
    prompt: str

@app.get("/", response_class=HTMLResponse)
async def get_index():
    with open("static/index.html", "r", encoding="utf-8") as f:
        return f.read()

@app.post("/api/upload-db")
async def upload_db(file: UploadFile = File(...)):
    session_id = str(uuid.uuid4())
    dest = UPLOAD_DIR / f"{session_id}.sqlite"
    content = await file.read()
    dest.write_bytes(content)

    try:
        engine = NL2SQLEngine.from_sqlite_file(
            str(dest),
            model_id=MODEL_ID,
            region_name=AWS_REGION,
        )
        engines[session_id] = engine
        session_files[session_id] = str(dest)
        # Persist so the user can reconnect after a restart without re-uploading.
        history_store.save_connection(session_id, file.filename or "SQLite DB",
                                      "sqlite_file", str(dest))
        return {"session_id": session_id, "name": file.filename or "SQLite DB",
                "message": "Database uploaded and connected successfully."}
    except Exception as e:
        try:
            os.remove(dest)  # don't leave an orphan file if the engine failed to init
        except OSError:
            pass
        return JSONResponse(status_code=400, content={"error": str(e)})

@app.post("/api/connect-url")
async def connect_url(req: ConnectUrlRequest):
    session_id = str(uuid.uuid4())
    try:
        # NL2SQLEngine.open() is smart: handles SQLAlchemy URLs, .db files, and .sql scripts
        engine = NL2SQLEngine.open(
            req.url,
            model_id=MODEL_ID,
            region_name=AWS_REGION,
        )
        engines[session_id] = engine
        # Persist (URL is encrypted at rest). Use a non-secret display name.
        display = req.url.split("@")[-1] if "@" in req.url else req.url
        history_store.save_connection(session_id, display, "url", req.url)
        return {"session_id": session_id, "name": display,
                "message": "Connected to database successfully."}
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": str(e)})

@app.post("/api/disconnect")
async def disconnect(session_id: str):
    """Release the in-memory engine but keep the saved connection (reconnectable later)."""
    _deactivate_session(session_id)
    return {"message": "Disconnected."}

@app.get("/api/connections")
async def list_connections():
    """Saved connections (most-recent first) for the Saved Connections panel."""
    return {"connections": history_store.list_connections(), "active": list(engines.keys())}

@app.post("/api/connections/activate")
async def activate_connection(session_id: str):
    """Reconnect a saved connection (re-create its engine). No re-upload needed."""
    try:
        await asyncio.to_thread(_activate_connection, session_id)
        rec = history_store.get_connection(session_id)
        return {"session_id": session_id,
                "name": (rec or {}).get("name", "Database"),
                "message": "Reconnected."}
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": str(e)})

@app.delete("/api/connections")
async def remove_connection(session_id: str):
    """Permanently delete a saved connection (and its uploaded file, if any)."""
    rec = history_store.get_connection(session_id)
    _deactivate_session(session_id)
    if rec and rec.get("kind") == "sqlite_file" and rec.get("source"):
        try:
            os.remove(rec["source"])
        except OSError:
            pass
    history_store.delete_connection(session_id)
    return {"message": "Connection deleted."}

@app.get("/api/chat/stream")
async def chat_stream(question: str, session_id: str):
    engine = engines.get(session_id)
    if not engine:
        return JSONResponse(status_code=400, content={"error": "Session not found. Please connect to a database first."})

    def _sse(event: str, data: dict) -> str:
        # default=_json_default so DB values like datetime/Decimal/bytes never crash the
        # stream (a serialization error here would otherwise freeze the UI mid-query).
        return f"event: {event}\ndata: {json.dumps(data, default=_json_default)}\n\n"

    async def event_generator():
        thread_id = str(uuid.uuid4())
        config = {"configurable": {"thread_id": thread_id}}
        history = session_history.get(session_id, [])
        glossary = history_store.get_glossary(session_id)  # semantic-layer definitions
        captured_sql = ""  # remembered so completed/confirmed turns can be saved to history
        logged = False     # ensure each query is written to query_log exactly once
        last_query_id = None  # id of the logged row, returned to the client for export

        def _log(status: str, rowcount: int | None = None, rows: list | None = None):
            nonlocal logged, last_query_id
            if logged:
                return None
            logged = True
            last_query_id = history_store.log_query(
                session_id, question, captured_sql, status, rowcount, rows,
            )
            return last_query_id

        # Intent routing: "which table contains X / where is X" -> deterministic value locator
        # (no LLM, scales to large DBs), instead of NL2SQL.
        locate_target = detect_locate_intent(question)
        if locate_target:
            captured_sql = f"-- cross-table value search: {locate_target}"
            yield _sse("status", {"message": f"Searching all tables for \"{locate_target}\"..."})
            try:
                data = await asyncio.to_thread(engine.locate_value, locate_target)
            except Exception as exc:  # noqa: BLE001
                _log("error", 0)
                yield _sse("error", {"error": str(exc)})
                yield _sse("done", {"status": "done"})
                return
            _log("completed", data.get("total_matches", 0))
            yield _sse("locate", data)
            yield _sse("done", {"status": "done"})
            return

        # graph.stream() is a SYNCHRONOUS generator and each step makes blocking
        # LLM/DB calls. Running it directly inside this async generator would block
        # the FastAPI event loop. Instead we drive it on a worker thread and hand
        # events back through an asyncio.Queue so the loop stays free.
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()
        _SENTINEL = object()

        def produce():
            try:
                for event in engine.graph.stream(
                    {"question": question, "conversation_history": history,
                     "glossary": glossary},
                    config=config, stream_mode="updates",
                ):
                    loop.call_soon_threadsafe(queue.put_nowait, ("update", event))
                # Check for interrupts (awaiting confirmation) once the stream drains.
                state = engine.graph.get_state(config)
                interrupts = state.tasks[0].interrupts if state.tasks else []
                if interrupts:
                    payload = interrupts[0].value if hasattr(interrupts[0], "value") else interrupts[0]
                    loop.call_soon_threadsafe(queue.put_nowait, ("interrupt", payload))
            except Exception as e:  # noqa: BLE001 - surfaced to the client as an SSE error
                loop.call_soon_threadsafe(queue.put_nowait, ("error", str(e)))
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, (_SENTINEL, None))

        yield _sse("status", {"message": "Analyzing request..."})
        worker = loop.run_in_executor(None, produce)

        terminal = False  # did we emit a result / error / confirm? (avoid a frozen UI)
        try:
            while True:
                kind, payload = await queue.get()
                if kind is _SENTINEL:
                    break
                if kind == "error":
                    _log("error", 0)
                    yield _sse("error", {"error": payload})
                    terminal = True
                    continue
                if kind == "interrupt":
                    # A write is awaiting confirmation; stash the turn so /confirm can
                    # record it into history once the user approves or cancels.
                    pending_turns[thread_id] = {
                        "session_id": session_id,
                        "question": question,
                        "sql": payload.get("sql") or captured_sql,
                    }
                    yield _sse("confirm", {
                        "thread_id": thread_id,
                        "operation": payload.get("operation"),
                        "sql": payload.get("sql"),
                        "message": payload.get("message"),
                    })
                    terminal = True
                    continue
                # kind == "update": a {node_name: state_update} dict
                for node_name, state_update in payload.items():
                    su = state_update if isinstance(state_update, dict) else {}
                    # A node can fail or refuse (classify -> MULTI/EMPTY/UNKNOWN,
                    # execute -> "Execution failed: ..."). Surface it instead of freezing.
                    if su.get("status") == "error" or su.get("error"):
                        _log("error", 0)
                        yield _sse("error", {"error": su.get("error", "The query could not be completed.")})
                        terminal = True
                        continue
                    if node_name == "load_schema":
                        yield _sse("status", {"message": "Loading schema..."})
                    elif node_name == "generate_sql":
                        yield _sse("status", {"message": "Generating SQL..."})
                        if su.get("sql"):
                            captured_sql = su["sql"]
                            yield _sse("sql", {"sql": su["sql"]})
                    elif node_name == "fix_sql":
                        # Self-heal: the first attempt failed; show the corrected SQL.
                        yield _sse("status", {"message": "Query failed - auto-fixing SQL..."})
                        if su.get("sql"):
                            captured_sql = su["sql"]
                            yield _sse("sql", {"sql": su["sql"]})
                    elif node_name == "classify":
                        yield _sse("status", {"message": "Checking safety..."})
                    elif node_name == "execute":
                        yield _sse("status", {"message": "Executing query..."})
                        if "rows" in su:
                            # Immediate (read) result completed -> save the turn to history.
                            _record_turn(session_id, question, captured_sql, su.get("answer", ""))
                            qid = _log("completed", su.get("rowcount", 0), su.get("rows", []))
                            yield _sse("result", {
                                "rows": su.get("rows", []),
                                "answer": su.get("answer", ""),
                                "rowcount": su.get("rowcount", 0),
                                "chart": su.get("chart"),
                                "query_id": qid,
                            })
                            terminal = True

            # Safety net: if the graph ended without a result/error/confirm, tell the UI
            # rather than leaving it stuck on the last status message.
            if not terminal:
                _log("error", 0)
                yield _sse("error", {"error": "No result was produced for this request."})
            yield _sse("done", {"status": "done"})
        finally:
            await worker  # ensure the worker thread finished cleanly

    return StreamingResponse(event_generator(), media_type="text/event-stream")

def _jsonable(obj):
    """Round-trip through json with our DB-value fallback so responses never fail to serialize."""
    return json.loads(json.dumps(obj, default=_json_default))


@app.get("/api/table/data")
async def table_data(session_id: str, table: str, limit: int = 200):
    """
    Direct table data view (NO LLM): SELECT * FROM <table> LIMIT n. Logged to history so it
    shows in the History panel and is exportable to CSV/XLSX like any other result.
    """
    engine = engines.get(session_id)
    if not engine:
        return JSONResponse(status_code=400, content={"error": "Session not found."})
    try:
        n = min(max(limit, 1), 1000)
        data = await asyncio.to_thread(engine.record_roots, table, n)
        rows = data.get("rows", [])
        sql = f"SELECT * FROM {table} LIMIT {n}"  # display/log only
        qid = history_store.log_query(
            session_id, f"View table: {table}", sql, "completed", len(rows), rows,
        )
        return _jsonable({"table": table, "rows": rows, "rowcount": len(rows), "query_id": qid})
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": str(e)})


@app.get("/api/records/root")
async def records_root(session_id: str, table: str, limit: int = 25):
    """Seed rows of a table for the records relationship tree."""
    engine = engines.get(session_id)
    if not engine:
        return JSONResponse(status_code=400, content={"error": "Session not found."})
    try:
        data = await asyncio.to_thread(engine.record_roots, table, min(max(limit, 1), 200))
        return _jsonable(data)
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": str(e)})


@app.get("/api/records/children")
async def records_children(session_id: str, table: str, pk: str, limit: int = 25):
    """Child records (grouped per child table) for one parent record. `pk` is a JSON {col: val}."""
    engine = engines.get(session_id)
    if not engine:
        return JSONResponse(status_code=400, content={"error": "Session not found."})
    try:
        pk_values = json.loads(pk)
        data = await asyncio.to_thread(
            engine.record_children, table, pk_values, min(max(limit, 1), 200)
        )
        return _jsonable({"children": data})
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": str(e)})


@app.get("/api/glossary")
async def get_glossary(session_id: str):
    """Business glossary terms for a connection."""
    return {"glossary": history_store.get_glossary(session_id)}

@app.post("/api/glossary")
async def add_glossary(req: GlossaryRequest):
    """Add or update a glossary term -> definition for a connection."""
    if not req.term.strip() or not req.definition.strip():
        return JSONResponse(status_code=400, content={"error": "Term and definition are required."})
    history_store.save_glossary_term(req.session_id, req.term.strip(), req.definition.strip())
    return {"message": "Saved.", "glossary": history_store.get_glossary(req.session_id)}

@app.delete("/api/glossary")
async def remove_glossary(session_id: str, term: str):
    """Delete a glossary term."""
    history_store.delete_glossary_term(session_id, term)
    return {"message": "Deleted.", "glossary": history_store.get_glossary(session_id)}

# Only these (logical, 2D) chart types may appear on a dashboard — keeps it sensible.
ALLOWED_DASH_TYPES = {"bar", "line", "area", "pie", "doughnut", "scatter", "histogram", "kpi"}

# Map color/theme words in a prompt to a theme name (for prompt-driven theming).
_THEME_WORDS = {
    "ocean":  ["blue", "ocean", "sky", "teal", "cyan", "aqua"],
    "forest": ["green", "forest", "emerald", "lime", "mint"],
    "sunset": ["red", "orange", "sunset", "warm", "amber", "coral", "rose"],
    "aurora": ["purple", "violet", "aurora", "lavender", "default", "indigo"],
    "mono":   ["gray", "grey", "mono", "monochrome", "minimal", "black", "white", "neutral"],
}
_VALID_THEMES = set(_THEME_WORDS.keys())


def _detect_theme(prompt: str):
    """
    Return a theme name if the prompt is clearly asking to recolor/retheme, else None.
    We require a styling-context word so a real data question (e.g. "count blue cars by
    year") is never hijacked into a theme change.
    """
    p = (prompt or "").lower()
    strong = any(w in p for w in ("theme", "palette", "recolor", "recolour"))
    style_ctx = strong or any(w in p for w in (
        "make it", "change", "switch", "style", "look",
        "color scheme", "colour scheme", "colors", "colours",
    ))
    matched = None
    for theme, words in _THEME_WORDS.items():
        if any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", p) for w in words):
            matched = theme
            break
    if matched and style_ctx:
        return matched
    if strong:               # explicit "theme/palette" with no color -> safe default
        return matched or history_store.DEFAULT_THEME
    return None


def _panel_payload(engine, panel):
    """Re-run a panel's SQL and attach a freshly-recommended chart spec."""
    rows = engine.run_readonly_sql(panel["sql"])
    chart = engine._recommend_chart(panel.get("title", ""), panel["sql"], "DQL", rows)
    ctype = (panel.get("chart_type") or "").strip()
    # Honour the stored chart type only if it's still a sensible option for this data.
    if ctype and (ctype == chart.get("type") or ctype in (chart.get("options") or [])):
        chart["type"] = ctype
    chart["hide_table"] = True  # dashboards show charts, not tables
    return {"id": panel["id"], "title": panel.get("title", ""),
            "rows": rows, "chart": chart}


@app.get("/api/dashboard")
async def get_dashboard(session_id: str):
    """Dashboard panels (metadata only) + theme settings."""
    return {"panels": history_store.list_panels(session_id),
            "settings": history_store.get_dashboard_settings(session_id)}


@app.post("/api/dashboard/pin")
async def pin_panel(req: DashboardPinRequest):
    """Pin a chart (from a chat result) to the dashboard."""
    ctype = (req.chart_type or "bar").lower()
    if ctype not in ALLOWED_DASH_TYPES:
        ctype = "bar"
    history_store.add_panel(req.session_id, req.title or "Chart", req.sql, ctype)
    return {"message": "Pinned.", "panels": history_store.list_panels(req.session_id)}


@app.delete("/api/dashboard/panel")
async def delete_panel(session_id: str, panel_id: int):
    history_store.delete_panel(session_id, panel_id)
    return {"message": "Removed.", "panels": history_store.list_panels(session_id)}


@app.post("/api/dashboard/clear")
async def clear_dashboard(session_id: str):
    history_store.clear_panels(session_id)
    return {"message": "Cleared."}


@app.post("/api/dashboard/theme")
async def set_dashboard_theme(req: DashboardThemeRequest):
    theme = req.theme if req.theme in _VALID_THEMES else history_store.DEFAULT_THEME
    history_store.set_dashboard_theme(req.session_id, theme)
    return {"message": "Theme updated.", "settings": {"theme": theme}}


@app.get("/api/dashboard/panel-data")
async def dashboard_panel_data(session_id: str, panel_id: int):
    """Live data + chart spec for one panel (re-runs its SQL)."""
    engine = engines.get(session_id)
    if not engine:
        return JSONResponse(status_code=400, content={"error": "Session not found."})
    panel = history_store.get_panel(session_id, panel_id)
    if not panel:
        return JSONResponse(status_code=404, content={"error": "Panel not found."})
    try:
        return _jsonable(await asyncio.to_thread(_panel_payload, engine, panel))
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": str(e)})


@app.post("/api/dashboard/prompt")
async def dashboard_prompt(req: DashboardPromptRequest):
    """One box for the dashboard: recolor on a theme request, else AI-generate panels."""
    # 1) Theme/recolor intent?
    theme = _detect_theme(req.prompt)
    if theme:
        history_store.set_dashboard_theme(req.session_id, theme)
        return {"action": "theme", "theme": theme, "settings": {"theme": theme}}

    # 2) Generate a dashboard, keeping only panels that yield a logical chart.
    engine = engines.get(req.session_id)
    if not engine:
        return JSONResponse(status_code=400, content={"error": "Session not found."})

    def _build():
        specs = engine.generate_dashboard(req.prompt)
        created = 0
        for s in specs:
            try:
                rows = engine.run_readonly_sql(s["sql"])
            except Exception:
                continue  # bad/unsafe SQL -> skip
            if not rows:
                continue
            chart = engine._recommend_chart(s["title"], s["sql"], "DQL", rows)
            ctype = chart.get("type")
            if ctype not in ALLOWED_DASH_TYPES:
                continue  # no logical chart for this data -> don't pin nonsense
            history_store.add_panel(req.session_id, s["title"], s["sql"], ctype)
            created += 1
        return created

    try:
        created = await asyncio.to_thread(_build)
        return {"action": "generate", "created": created,
                "panels": history_store.list_panels(req.session_id)}
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": str(e)})


@app.get("/api/suggestions")
async def get_suggestions(session_id: str):
    """Schema-aware starter questions for autocomplete (cached per connection)."""
    engine = engines.get(session_id)
    if not engine:
        return {"suggestions": []}
    try:
        qs = await asyncio.to_thread(engine.suggest_questions, 8)
        return {"suggestions": qs}
    except Exception:
        return {"suggestions": []}  # non-fatal


@app.get("/api/locate")
async def locate_value(session_id: str, value: str, mode: str = "exact", limit: int = 50):
    """Cross-table value locator: find which tables/columns contain a value (+ matching rows)."""
    engine = engines.get(session_id)
    if not engine:
        return JSONResponse(status_code=400, content={"error": "Session not found."})
    if mode not in ("exact", "contains"):
        mode = "exact"
    try:
        data = await asyncio.to_thread(
            engine.locate_value, value, mode, min(max(limit, 1), 200)
        )
        history_store.log_query(
            session_id, f"Locate value: {value}",
            f"-- cross-table value search ({mode})", "completed", data.get("total_matches", 0),
        )
        return _jsonable(data)
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": str(e)})


@app.get("/api/schema")
async def get_schema(session_id: str):
    """Structured schema (tables/columns/types/FKs) for the Schema Browser tree."""
    engine = engines.get(session_id)
    if not engine:
        return JSONResponse(status_code=400, content={"error": "Session not found."})
    try:
        # Reflection can block on server DBs; run it off the event loop.
        schema = await asyncio.to_thread(engine.get_schema_structured)
        return {"schema": schema}
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": str(e)})

@app.get("/api/history")
async def get_history(session_id: str, limit: int = 100):
    """Return the session's past queries (newest first) for the History panel."""
    return {"history": history_store.get_history(session_id, limit)}


def _excel_cell(v):
    """openpyxl accepts only primitives/None; stringify anything else (e.g. nested JSON)."""
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return str(v)


@app.get("/api/export")
async def export_query(session_id: str, query_id: int, format: str = "csv"):
    """
    Download a stored query result as CSV or XLSX. (PDF export is generated client-side so
    it can include the rendered charts.) Rows are read from the query_log snapshot.
    """
    rec = history_store.get_query(query_id, session_id=session_id)
    if not rec:
        return JSONResponse(status_code=404, content={"error": "Query not found for this session."})
    rows = rec.get("rows") or []
    headers = list(rows[0].keys()) if rows else []
    fmt = (format or "csv").lower()
    fname = f"query_{query_id}"

    if fmt == "csv":
        def generate():
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(headers)
            yield buf.getvalue(); buf.seek(0); buf.truncate(0)
            for r in rows:
                writer.writerow([r.get(h, "") for h in headers])
                yield buf.getvalue(); buf.seek(0); buf.truncate(0)
        return StreamingResponse(
            generate(), media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}.csv"'},
        )

    if fmt in ("xlsx", "excel"):
        try:
            from openpyxl import Workbook
        except ImportError:
            return JSONResponse(status_code=500,
                                content={"error": "openpyxl is not installed on the server."})
        wb = Workbook()
        ws = wb.active
        ws.title = "Results"
        if headers:
            ws.append(headers)
            for r in rows:
                ws.append([_excel_cell(r.get(h)) for h in headers])
        bio = io.BytesIO()
        wb.save(bio)
        bio.seek(0)
        return StreamingResponse(
            bio,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{fname}.xlsx"'},
        )

    return JSONResponse(status_code=400, content={"error": f"Unsupported format: {format}"})

@app.post("/api/rephrase")
async def rephrase(req: RephraseRequest):
    """Rewrite a failed question into a clearer phrasing (powers the 'Retry' button)."""
    engine = engines.get(req.session_id)
    if not engine:
        return JSONResponse(status_code=400, content={"error": "Session not found."})
    try:
        # rephrase_question makes a blocking LLM call; run it off the event loop.
        new_q = await asyncio.to_thread(engine.rephrase_question, req.question)
        return {"rephrased": new_q}
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": str(e)})

@app.post("/api/chat/confirm")
async def chat_confirm(thread_id: str, approve: bool, session_id: str):
    engine = engines.get(session_id)
    if not engine:
        return JSONResponse(status_code=400, content={"error": "Session not found."})
        
    try:
        final_result = engine.confirm(thread_id, approve=approve)
        # Record the confirmed/cancelled write into conversation history.
        pending = pending_turns.pop(thread_id, None)
        if pending:
            sql = final_result.get("sql") or pending.get("sql", "")
            _record_turn(pending["session_id"], pending["question"], sql,
                         final_result.get("answer", ""))
            qid = history_store.log_query(
                pending["session_id"], pending["question"], sql,
                final_result.get("status", "unknown"),
                final_result.get("rowcount") or 0,
                final_result.get("rows") or [],
            )
            final_result["query_id"] = qid
        return final_result
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": str(e)})

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
