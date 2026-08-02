import asyncio
import csv
import io
import json
import shutil
from contextlib import suppress
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Query
from fastapi.responses import StreamingResponse, Response
from pydantic import BaseModel
from loguru import logger

from app.config.settings import get_settings
from app.database_comm.connection_manager import ConnectionManager
from app.database_comm.security import QuerySanitizer
from app.api.v1.schemas.database import (
    ConnectionCreateRequest, ConnectionResponse, ConnectionListResponse,
    ConnectionTestResponse, SchemaResponse, TableSchema, ColumnSchema,
    QueryRequest, QueryResultResponse, FileUploadResponse,
    ConfirmationRequest, ConfirmationResponse,
)

router = APIRouter(prefix="/db", tags=["Database"])
settings = get_settings()

# Emit an SSE keep-alive comment after this many seconds of agent silence so the
# dev proxy / browser never drops a long-running stream during slow LLM calls.
_SSE_HEARTBEAT_SECONDS = 15


def _json_default(o):
    """Fallback serializer for values json.dumps can't handle natively.

    DuckDB/MySQL/Postgres rows can contain datetime, date, time, timedelta,
    Decimal, bytes, UUID, etc. Without this, SSE streaming dies with
    "Object of type datetime is not JSON serializable". Handles every common
    DB scalar so any table streams cleanly regardless of column types.
    """
    import datetime as _dt
    from decimal import Decimal
    import uuid as _uuid

    if isinstance(o, (_dt.datetime, _dt.date, _dt.time)):
        return o.isoformat()
    if isinstance(o, _dt.timedelta):
        return o.total_seconds()
    if isinstance(o, Decimal):
        return float(o)
    if isinstance(o, (bytes, bytearray, memoryview)):
        try:
            return bytes(o).decode("utf-8", errors="replace")
        except Exception:
            return str(o)
    if isinstance(o, _uuid.UUID):
        return str(o)
    if isinstance(o, set):
        return list(o)
    if hasattr(o, "item"):  # numpy scalar (np.int64, np.float64, ...)
        try:
            return o.item()
        except Exception:
            pass
    return str(o)

_db_storage_dir = str(Path(settings.upload_dir).parent / "db_connections")
# Reuse the persistent OAuth key when DB_ENCRYPTION_KEY is unset (matches the
# fallback used everywhere else). Without a persistent key, CredentialEncryptor
# generates an ephemeral key on every restart and stored DB passwords become
# undecryptable → schema/query 500s. DB key wins if explicitly set.
_encryption_key = settings.db_encryption_key or settings.oauth_encryption_key or None
_conn_manager = ConnectionManager(storage_dir=_db_storage_dir, encryption_key=_encryption_key)


def _cfg_to_resp(config, active_ids):
    return ConnectionResponse(
        id=config.id, name=config.name, connector_type=config.connector_type,
        created_at=config.created_at, file_path=config.file_path,
        host=config.host, port=config.port, database=config.database,
        username=config.username, ssl=config.ssl, is_active=config.id in active_ids,
    )


@router.post("/connections", response_model=ConnectionResponse, status_code=201)
async def create_connection(request: ConnectionCreateRequest):
    try:
        config = await _conn_manager.create_connection(
            name=request.name, connector_type=request.connector_type,
            file_path=request.file_path, host=request.host, port=request.port,
            database=request.database, username=request.username,
            password=request.password, ssl=request.ssl,
        )
        return _cfg_to_resp(config, set(_conn_manager._active_connectors))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/connections", response_model=ConnectionListResponse)
async def list_connections():
    cfgs = _conn_manager.list_connections()
    active = set(_conn_manager._active_connectors)
    return ConnectionListResponse(connections=[_cfg_to_resp(c, active) for c in cfgs], total=len(cfgs))


@router.post("/connections/{connection_id}/test", response_model=ConnectionTestResponse)
async def test_connection(connection_id: str):
    if not _conn_manager.get_connection(connection_id):
        raise HTTPException(status_code=404, detail="Connection not found")
    try:
        ok = await _conn_manager.test_connection(connection_id)
        return ConnectionTestResponse(connection_id=connection_id, success=ok,
                                      message="Connection successful" if ok else "Connection failed")
    except Exception as e:
        return ConnectionTestResponse(connection_id=connection_id, success=False, message=str(e))


@router.delete("/connections/{connection_id}")
async def delete_connection(connection_id: str):
    if not await _conn_manager.delete_connection(connection_id):
        raise HTTPException(status_code=404, detail="Connection not found")
    return {"message": "Connection deleted", "connection_id": connection_id}


@router.get("/connections/{connection_id}/schema", response_model=SchemaResponse)
async def get_schema(connection_id: str):
    if not _conn_manager.get_connection(connection_id):
        raise HTTPException(status_code=404, detail="Connection not found")
    try:
        schema = await _conn_manager.get_schema(connection_id)
        return SchemaResponse(
            connection_id=connection_id,
            database_name=schema.database_name,
            connector_type=schema.connector_type,
            tables=[
                TableSchema(
                    name=t.name, row_count=t.row_count,
                    columns=[ColumnSchema(name=c.name, data_type=c.data_type, nullable=c.nullable,
                                         is_primary_key=c.is_primary_key, default_value=c.default_value,
                                         foreign_key=c.foreign_key) for c in t.columns],
                )
                for t in schema.tables
            ],
        )
    except Exception as e:
        logger.error(f"Schema error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ── Semantic layer / business glossary ───────────────────────────────────────

class GlossaryTermRequest(BaseModel):
    term: str
    definition: str


@router.get("/connections/{connection_id}/glossary")
async def list_glossary(connection_id: str):
    """All business terms → definitions for this connection (the semantic layer)."""
    from app.database_comm.metadata_store import get_glossary
    return {"connection_id": connection_id, "terms": await get_glossary(connection_id)}


@router.post("/connections/{connection_id}/glossary")
async def upsert_glossary_term(connection_id: str, req: GlossaryTermRequest):
    """Add or update one glossary term (create/edit from the Settings UI)."""
    from app.database_comm.metadata_store import add_glossary_term
    term = req.term.strip()
    if not term or not req.definition.strip():
        raise HTTPException(status_code=400, detail="term and definition are required")
    await add_glossary_term(connection_id, term, req.definition.strip())
    return {"ok": True, "term": term}


@router.delete("/connections/{connection_id}/glossary/{term}")
async def delete_glossary_term_endpoint(connection_id: str, term: str):
    from app.database_comm.metadata_store import delete_glossary_term
    await delete_glossary_term(connection_id, term)
    return {"ok": True, "term": term}


# ── Certified metrics (the governed semantic layer) ──────────────────────────

class MetricRequest(BaseModel):
    name: str                       # canonical term, e.g. "revenue"
    sql_expr: str                   # authoritative expression, e.g. "SUM(o.amount)"
    base_table: str = ""            # "orders o"
    joins: str = ""                 # "JOIN customers c ON c.id = o.customer_id"
    filters: str = ""               # "o.status <> 'refunded'"   ← the silent-wrong-answer guard
    grain: str = ""                 # "one row per order"        ← the double-count guard
    synonyms: str = ""              # "sales,turnover"
    description: str = ""


@router.get("/connections/{connection_id}/metrics")
async def list_metrics(connection_id: str):
    """Certified metrics for this connection — SQL definitions the agent MUST use."""
    from app.database_comm.metadata_store import get_metrics
    return {"connection_id": connection_id, "metrics": await get_metrics(connection_id)}


@router.post("/connections/{connection_id}/metrics")
async def upsert_metric_endpoint(connection_id: str, req: MetricRequest):
    from app.database_comm.metadata_store import upsert_metric
    if not req.name.strip() or not req.sql_expr.strip():
        raise HTTPException(status_code=400, detail="name and sql_expr are required")
    await upsert_metric(connection_id, req.name, req.sql_expr, req.base_table,
                        req.joins, req.filters, req.grain, req.synonyms, req.description)
    return {"ok": True, "name": req.name.strip().lower()}


@router.delete("/connections/{connection_id}/metrics/{name}")
async def delete_metric_endpoint(connection_id: str, name: str):
    from app.database_comm.metadata_store import delete_metric
    await delete_metric(connection_id, name)
    return {"ok": True, "name": name}


# ── Accuracy benchmark ───────────────────────────────────────────────────────

class EvalCaseRequest(BaseModel):
    question: str
    expected_sql: str = ""          # gold SQL — its RESULT is what's compared
    expected_value: str = ""        # or a literal answer, for scalar questions
    tags: str = ""


@router.get("/connections/{connection_id}/eval/cases")
async def list_eval_cases(connection_id: str):
    from app.database_comm.metadata_store import get_eval_cases
    return {"connection_id": connection_id, "cases": await get_eval_cases(connection_id)}


@router.post("/connections/{connection_id}/eval/cases")
async def add_eval_case_endpoint(connection_id: str, req: EvalCaseRequest):
    from app.database_comm.metadata_store import add_eval_case
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="question is required")
    if not req.expected_sql.strip() and not req.expected_value.strip():
        raise HTTPException(status_code=400,
                            detail="provide expected_sql or expected_value — a case with "
                                   "neither cannot be scored")
    case_id = await add_eval_case(connection_id, req.question.strip(),
                                  req.expected_sql.strip(), req.expected_value.strip(),
                                  req.tags.strip())
    return {"ok": True, "id": case_id}


@router.delete("/connections/{connection_id}/eval/cases/{case_id}")
async def delete_eval_case_endpoint(connection_id: str, case_id: int):
    from app.database_comm.metadata_store import delete_eval_case
    await delete_eval_case(case_id)
    return {"ok": True, "id": case_id}


@router.post("/connections/{connection_id}/eval/run")
async def run_eval(connection_id: str, label: str = "run"):
    """Run the suite and report MEASURED accuracy on this connection's own schema.

    Slow by design — every case goes through the real agent. Label runs (e.g.
    'baseline' vs 'with-metrics') to compare the effect of a change.
    """
    from app.database_comm.benchmark import run_suite
    return await run_suite(connection_id, label=label)


@router.get("/connections/{connection_id}/eval/runs")
async def list_eval_runs(connection_id: str, limit: int = 20):
    from app.database_comm.metadata_store import get_eval_runs
    return {"connection_id": connection_id,
            "runs": await get_eval_runs(connection_id, limit)}


@router.post("/connections/{connection_id}/glossary/generate")
async def generate_glossary(connection_id: str):
    """Auto-draft the glossary from this database's schema via the LLM, save it, and
    return the terms for the user to review/edit."""
    if not _conn_manager.get_connection(connection_id):
        raise HTTPException(status_code=404, detail="Connection not found")
    from app.database_comm.db_agent import DBAgentState, analyze_schema, _build_schema_text
    from app.database_comm.glossary_service import generate_and_save_glossary
    try:
        state = DBAgentState(question="", connection_ids=[connection_id])
        state = await analyze_schema(state, _conn_manager)
        schema_text = _build_schema_text(state.schemas)
        terms = await generate_and_save_glossary(connection_id, schema_text)
        return {"ok": True, "connection_id": connection_id, "count": len(terms), "terms": terms}
    except Exception as e:
        logger.error(f"Glossary generation error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/connections/{connection_id}/tables/{table_name}/data", response_model=QueryResultResponse)
async def get_table_data(
    connection_id: str, table_name: str,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
    sort_column: Optional[str] = None,
    sort_order: str = Query("asc", pattern="^(asc|desc)$"),
    filter_expr: Optional[str] = None,
):
    if not _conn_manager.get_connection(connection_id):
        raise HTTPException(status_code=404, detail="Connection not found")
    try:
        r = await _conn_manager.get_table_data(
            conn_id=connection_id, table_name=table_name,
            page=page, page_size=page_size,
            sort_column=sort_column, sort_order=sort_order, filter_expr=filter_expr,
        )
        return QueryResultResponse(columns=r.columns, rows=r.rows, row_count=r.row_count,
                                   total_rows=r.total_rows, execution_time_ms=r.execution_time_ms,
                                   query=r.query, page=page, page_size=page_size)
    except Exception as e:
        logger.error(f"Table data error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/query", response_model=QueryResultResponse)
async def execute_query(request: QueryRequest):
    if not _conn_manager.get_connection(request.connection_id):
        raise HTTPException(status_code=404, detail="Connection not found")
    try:
        sanitized = QuerySanitizer.sanitize(request.query, read_only=True)
        r = await _conn_manager.execute_query(conn_id=request.connection_id, sql=sanitized,
                                              page=request.page, page_size=request.page_size)
        return QueryResultResponse(columns=r.columns, rows=r.rows, row_count=r.row_count,
                                   total_rows=r.total_rows, execution_time_ms=r.execution_time_ms,
                                   query=r.query, page=request.page, page_size=request.page_size)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Query error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/upload", response_model=FileUploadResponse)
async def upload_database_file(file: UploadFile = File(...), name: Optional[str] = Form(None)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="No filename")
    ext = Path(file.filename).suffix.lower()
    type_map = {".db":"sqlite",".sqlite":"sqlite",".sqlite3":"sqlite",
                ".csv":"csv",".tsv":"csv",".xlsx":"excel",".xls":"excel",
                ".parquet":"parquet",".json":"json"}
    connector_type = type_map.get(ext)
    if not connector_type:
        raise HTTPException(status_code=400, detail=f"Unsupported: {ext}")

    upload_dir = Path(_db_storage_dir) / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    file_path = upload_dir / file.filename

    with open(file_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    display_name = name or Path(file.filename).stem
    config = None
    try:
        config = await _conn_manager.create_connection(name=display_name,
                                                        connector_type=connector_type,
                                                        file_path=str(file_path))
        schema = await _conn_manager.get_schema(config.id)
        return FileUploadResponse(
            connection_id=config.id, name=display_name, connector_type=connector_type,
            tables=[TableSchema(name=t.name, row_count=t.row_count,
                                columns=[ColumnSchema(name=c.name, data_type=c.data_type) for c in t.columns])
                    for t in schema.tables],
            message=f"'{file.filename}' uploaded successfully",
        )
    except Exception as e:
        # Roll back both artifacts: don't leave a saved connection pointing at a
        # file we're about to delete (that orphan later 500s with "unable to open
        # database file"), and don't leave the upload on disk.
        if config is not None:
            with suppress(Exception):
                await _conn_manager.delete_connection(config.id)
        if file_path.exists():
            with suppress(Exception):
                file_path.unlink()
        logger.error(f"Upload error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ── NL-to-SQL Agent (SSE streaming) ──────────────────────────────────────────

class NLQueryRequest(BaseModel):
    question: str
    connection_ids: list[str]
    session_id: Optional[str] = None   # conversation-memory key for follow-ups


@router.post("/nl-query/stream")
async def nl_query_stream(request: NLQueryRequest):
    """
    Natural language database query with SSE streaming.
    Uses the ReAct DB agent to: Analyze Schema → Generate SQL → Validate → Execute → Summarize.
    Streams thinking steps, SQL, results, and answer via Server-Sent Events.
    """
    for conn_id in request.connection_ids:
        if not _conn_manager.get_connection(conn_id):
            raise HTTPException(status_code=404, detail=f"Connection not found: {conn_id}")

    from app.database_comm.db_agent import DBAgent
    agent = DBAgent(conn_manager=_conn_manager)

    async def event_stream():
        # The agent can spend tens of seconds inside a single slow LLM call
        # between events (multi-step reads on a slow model). A silent SSE stream
        # gets dropped by the dev proxy / browser → the client sees "network
        # error" while the backend keeps working. A producer task drains the
        # agent into a queue; the reader emits a keep-alive comment whenever the
        # agent goes quiet, so the connection never idles out.
        #
        # We drain via a queue rather than `wait_for(agen.__anext__())` because
        # cancelling __anext__ on a timeout would corrupt the async generator.
        queue: asyncio.Queue = asyncio.Queue()

        async def producer():
            try:
                async for event in agent.run_stream(
                    question=request.question,
                    connection_ids=request.connection_ids,
                    session_id=request.session_id,
                ):
                    await queue.put(("event", event))
            except Exception as e:
                logger.error(f"NL query stream error: {e}")
                await queue.put(("error", str(e)))
            finally:
                await queue.put(("done", None))

        task = asyncio.create_task(producer())
        try:
            while True:
                try:
                    kind, payload = await asyncio.wait_for(
                        queue.get(), timeout=_SSE_HEARTBEAT_SECONDS
                    )
                except asyncio.TimeoutError:
                    # SSE comment line — ignored by the client parser, but it
                    # keeps the TCP connection alive through the proxy/browser.
                    yield ": keepalive\n\n"
                    continue
                if kind == "done":
                    break
                if kind == "error":
                    yield f"data: {json.dumps({'type': 'error', 'data': payload}, default=_json_default)}\n\n"
                    continue
                yield f"data: {json.dumps(payload, default=_json_default)}\n\n"
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


class DashboardRequest(BaseModel):
    connection_id: str
    goal: Optional[str] = None
    # None → the panel count is derived DYNAMICALLY from the goal (see _panels_for_goal).
    max_panels: Optional[int] = None


@router.post("/dashboard/stream")
async def dashboard_stream(request: DashboardRequest):
    """Whole-database dashboard: an LLM plans ~6 analytics from the schema, each answered
    by the NL→SQL DB agent (same trust + chart-critic guarantees). Streams the plan and
    each verified panel via SSE (mirrors the nl-query stream + keep-alive heartbeat)."""
    if not _conn_manager.get_connection(request.connection_id):
        raise HTTPException(status_code=404, detail=f"Connection not found: {request.connection_id}")

    from app.database_comm.dashboard_builder import build_dashboard

    async def event_stream():
        queue: asyncio.Queue = asyncio.Queue()

        async def producer():
            try:
                async for ev in build_dashboard(
                    _conn_manager, request.connection_id,
                    request.goal or "", request.max_panels,
                ):
                    await queue.put(("event", ev))
            except Exception as e:
                logger.error(f"Dashboard stream error: {e}")
                await queue.put(("error", str(e)))
            finally:
                await queue.put(("done", None))

        task = asyncio.create_task(producer())
        try:
            while True:
                try:
                    kind, payload = await asyncio.wait_for(queue.get(), timeout=_SSE_HEARTBEAT_SECONDS)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if kind == "done":
                    break
                if kind == "error":
                    yield f"data: {json.dumps({'type': 'error', 'error': payload}, default=_json_default)}\n\n"
                    continue
                yield f"data: {json.dumps(payload, default=_json_default)}\n\n"
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@router.post("/nl-query")
async def nl_query(request: NLQueryRequest):
    """Non-streaming NL-to-SQL query. Returns full result at once."""
    for conn_id in request.connection_ids:
        if not _conn_manager.get_connection(conn_id):
            raise HTTPException(status_code=404, detail=f"Connection not found: {conn_id}")

    from app.database_comm.db_agent import DBAgent
    agent = DBAgent(conn_manager=_conn_manager)

    state = await agent.run(
        question=request.question,
        connection_ids=request.connection_ids,
        session_id=request.session_id,
    )

    if state.error:
        raise HTTPException(status_code=500, detail=state.error)

    return {
        "answer": state.answer,
        "sql": state.generated_sql,
        "results": state.results,
        "trust_report": state.trust_report,
        "thinking_steps": state.thinking_steps,
        "execution_time_ms": state.execution_time_ms,
        "intent": {
            "intent": state.intent.intent.value,
            "operation": state.intent.operation,
            "risk_level": state.intent.risk_level,
            "summary": state.intent.summary,
            "requires_confirmation": state.intent.requires_confirmation,
        } if state.intent else None,
        "confirmation_id": state.confirmation_id,
        "requires_confirmation": state.requires_confirmation,
    }


# ── Confirmation Endpoint ─────────────────────────────────────────────────────


@router.post("/nl-query/confirm", response_model=ConfirmationResponse)
async def confirm_nl_query(request: ConfirmationRequest):
    """
    Confirm, cancel, or edit a pending DML/DDL operation.

    Actions:
      - execute: Run the SQL as-is
      - cancel:  Discard the pending operation
      - edit:    Run with the edited SQL instead
    """
    from app.database_comm.db_agent import DBAgent, get_pending, remove_pending

    if request.action == "cancel":
        remove_pending(request.confirmation_id)
        return ConfirmationResponse(
            success=True,
            confirmation_id=request.confirmation_id,
            action="cancel",
            answer="Operation cancelled.",
        )

    agent = DBAgent(conn_manager=_conn_manager)
    pending = get_pending(request.confirmation_id)

    try:
        if pending:
            # Normal path: server-side pending state is still available.
            edited_sql = request.edited_sql if request.action == "edit" else None
            state = await agent.execute_confirmed(
                confirmation_id=request.confirmation_id,
                edited_sql=edited_sql,
            )
        else:
            # Resilient fallback: the in-memory pending was lost (reload / TTL /
            # other worker). The user already confirmed in the UI, so execute the
            # SQL they echoed back. It's re-validated server-side before running.
            sql = request.edited_sql if request.action == "edit" else request.sql
            if not sql or not request.connection_ids:
                return ConfirmationResponse(
                    success=False,
                    confirmation_id=request.confirmation_id,
                    action=request.action,
                    error="Confirmation expired or not found. Please regenerate the query.",
                )
            state = await agent.execute_direct(
                sql=sql,
                connection_ids=request.connection_ids,
                session_id=request.session_id,
            )

        if state.error:
            return ConfirmationResponse(
                success=False,
                confirmation_id=request.confirmation_id,
                action=request.action,
                error=state.error,
            )

        results = None
        if state.results:
            results = QueryResultResponse(
                columns=state.results.get("columns", []),
                rows=state.results.get("rows", []),
                row_count=state.results.get("row_count", 0),
                total_rows=state.results.get("total_rows"),
                execution_time_ms=state.results.get("execution_time_ms", 0),
                query=state.results.get("query", ""),
            )

        return ConfirmationResponse(
            success=True,
            confirmation_id=request.confirmation_id,
            action=request.action,
            results=results,
            answer=state.answer,
        )

    except Exception as e:
        logger.error(f"Confirmation execution error: {e}")
        return ConfirmationResponse(
            success=False,
            confirmation_id=request.confirmation_id,
            action=request.action,
            error=str(e),
        )


# ── Query History (F2) ────────────────────────────────────────────────────────


@router.get("/history")
async def get_query_history(
    connection_id: str = Query(..., description="Owning connection to scope history to"),
    limit: int = Query(50, ge=1, le=500),
):
    """Recent persisted query turns for a connection (newest first).

    The heavy `result_rows` snapshot is omitted from the list payload — it's only
    read on demand by the export endpoint (F3)."""
    from app.database_comm import metadata_store

    rows = await metadata_store.get_history(connection_id, limit)
    for r in rows:
        r.pop("result_rows", None)
    return {"history": rows, "total": len(rows)}


# ── Export results to CSV / XLSX (F3) ─────────────────────────────────────────


def _excel_cell(v):
    """Coerce a snapshot cell to something openpyxl can write. Snapshot values are
    already JSON primitives; collapse any stray list/dict to a string."""
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return json.dumps(v, default=str)


@router.get("/export")
async def export_query_result(
    query_id: int = Query(..., description="query_log id to export"),
    connection_id: str = Query(..., description="Owning connection (tenant check)"),
    format: str = Query("csv", pattern="^(csv|xlsx)$"),
):
    """Download a past query's results as CSV or XLSX, read from the query_log
    snapshot. Tenant-checked: the row must belong to `connection_id`."""
    from app.database_comm import metadata_store

    rec = await metadata_store.get_query(query_id, connection_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Query not found for this connection")

    snap = rec.get("result_rows")
    data = json.loads(snap) if snap else {"columns": [], "rows": []}
    columns = data.get("columns", []) or []
    rows = data.get("rows", []) or []
    fname = f"query_{query_id}"

    if format == "xlsx":
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Results"
        ws.append([str(c) for c in columns])
        for row in rows:
            ws.append([_excel_cell(v) for v in row])
        bio = io.BytesIO()
        wb.save(bio)
        return Response(
            content=bio.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{fname}.xlsx"'},
        )

    # CSV (default). utf-8-sig so Excel opens UTF-8 cleanly.
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(columns)
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
    return Response(
        content=buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}.csv"'},
    )


# ── Cross-table Value Locator (F5) ────────────────────────────────────────────


@router.get("/locate")
async def locate_value(
    connection_id: str = Query(..., description="Connection to search"),
    value: str = Query(..., description="Value to find across all tables"),
    mode: str = Query("exact", pattern="^(exact|contains)$"),
):
    """Find which tables/columns in a connection contain a value (searches the data,
    not the schema). Returns grouped hits with the matching rows."""
    if not _conn_manager.get_connection(connection_id):
        raise HTTPException(status_code=404, detail="Connection not found")

    from app.database_comm.db_agent import DBAgent
    agent = DBAgent(conn_manager=_conn_manager)
    return await agent.locate_value(value, [connection_id], mode=mode)
