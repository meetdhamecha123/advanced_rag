"""
Unified Agent endpoint — one prompt → RAG answer + (optional) MCP action.

This is the flagship surface that fuses the two halves of the system:
grounded retrieval and confirmation-gated tool actions.

    POST /agent/run

Destructive actions pause inside the workflow and surface through the existing
confirmation flow: poll GET /mcp/pending and resolve with POST /mcp/confirm/{id}
or POST /mcp/cancel/{id}. The request to /agent/run stays open until the action
is confirmed/rejected or times out (same long-poll model as /mcp/workflow).
"""

import asyncio
import json
import time
from contextlib import suppress

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger

from app.db.database import get_db_session, AsyncSessionLocal
from app.services.unified_agent_service import UnifiedAgentService

# Emit an SSE keep-alive comment if the agent goes quiet for this long, so the
# browser/proxy never drops a long-running reasoning stream mid-think.
_SSE_HEARTBEAT_SECONDS = 15


router = APIRouter(prefix="/agent", tags=["agent"])


class AgentRunRequest(BaseModel):
    prompt: str
    user_id: str = ""                       # required only if the plan needs an action
    document_ids: list[str] | None = None   # scope RAG to specific documents
    connection_ids: list[str] | None = None # scope db_query to specific DBs (else: all saved)
    session_id: str | None = None           # stable id for DB memory + audit continuity
    top_k: int = 10
    use_reasoning: bool = True
    dry_run: bool = False                    # preview actions without executing them
    history: list[dict] | None = None        # recent {role, content} turns for context
    deep_research: bool = False              # run the multi-round web research planner
    web_search: bool = False                 # nudge the agent to prefer a live web lookup
    model_mode: str = "auto"                 # Claude tier: 'opus' | 'haiku' | 'auto' (per-question)


class AgentRunResponse(BaseModel):
    prompt: str
    answer: str
    citations: list = Field(default_factory=list)
    confidence_score: float | None = None
    confidence_level: str | None = None
    needs_rag: bool = False
    rag_query: str | None = None
    planned_actions: list = Field(default_factory=list)
    workflow: dict | None = None
    error: str | None = None
    elapsed_ms: float = 0.0


@router.post("/run", response_model=AgentRunResponse)
async def run_agent(
    request: AgentRunRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """Plan → retrieve (RAG) → act (confirmation-gated MCP), from one prompt."""
    start = time.perf_counter()
    logger.info(f"🤖 Unified agent: {request.prompt[:80]}")

    service = UnifiedAgentService()
    result = await service.run(
        prompt=request.prompt,
        user_id=request.user_id,
        document_ids=request.document_ids,
        db=db,
        top_k=request.top_k,
        use_reasoning=request.use_reasoning,
        dry_run=request.dry_run,
    )

    payload = result.to_dict()
    payload["elapsed_ms"] = round((time.perf_counter() - start) * 1000, 1)
    return AgentRunResponse(**payload)


# ── Autonomous agentic loop (SSE streaming "thinking process") ───────────────


@router.post("/run/stream")
async def run_agent_stream(request: AgentRunRequest):
    """Autonomous loop: think → act → observe, repeated until the goal is met
    or proven unreachable. Streams the live reasoning timeline over SSE.

    Event types (one JSON object per `data:` line):
      {"type":"thinking",  "data":{phase,title,detail,icon,status}}  — reasoning step
      {"type":"iteration", "data":{n,max}}                           — loop counter
      {"type":"action",    "data":{provider,action,params,status,summary}} — tool call
      {"type":"db_step",   "data":{id,question,connection_ids,status}}     — DB query (parent)
      {"type":"db_substep","data":{parent,event}}                    — nested DB-agent event
      {"type":"db_verification","data":{parent,verdict,label,checks}} — read trust check
      {"type":"answer",    "data":"<final answer>"}                  — the result
      {"type":"done",      "data":{iterations,achieved}}             — completion
      {"type":"error",     "data":"<message>"}                       — failure
    """
    from app.services.agentic_loop import AgenticLoop

    logger.info(f"🔁 Agentic loop: {request.prompt[:80]} (deep_research={request.deep_research})")

    async def event_stream():
        # Drain the loop into a queue so the reader can emit keep-alives whenever
        # the agent stalls inside a slow LLM/tool call (mirrors the DB stream).
        queue: asyncio.Queue = asyncio.Queue()

        async def producer():
            # Own DB session for the full stream — a request-scoped Depends session
            # could be torn down before the generator finishes yielding.
            try:
                # Deep research mode → the multi-round web planner (its own service),
                # which streams the SAME event shape as the agentic loop.
                # BUT anything that must DELIVER a result — "send it / the above to Slack",
                # "… and email it", "… as a PDF to #social" — has to go to the AGENT (it has
                # reuse + delivery + the verifier); the research planner can't send/upload
                # anything and would just re-research. So a reuse OR delivery intent overrides
                # the deep-research toggle. (The agent still gathers deeply on its own.)
                from app.orchestration.plan import wants_reuse as _wants_reuse, extract_delivery
                _dlv = extract_delivery(request.prompt)
                _needs_agent = _wants_reuse(request.prompt) or _dlv.is_share or _dlv.wants_pdf
                if request.deep_research and not _needs_agent:
                    from app.services.deep_research import DeepResearchService
                    async for event in DeepResearchService().run_stream(
                        prompt=request.prompt,
                        user_id=request.user_id,
                        history=request.history,
                        session_id=request.session_id,
                    ):
                        await queue.put(("event", event))
                    return
                async with AsyncSessionLocal() as db:
                    loop = AgenticLoop()
                    async for event in loop.run_stream(
                        prompt=request.prompt,
                        user_id=request.user_id,
                        document_ids=request.document_ids,
                        connection_ids=request.connection_ids,
                        db=db,
                        top_k=request.top_k,
                        history=request.history,
                        session_id=request.session_id,
                        deep_research=request.deep_research,
                        web_search=request.web_search,
                        model_mode=request.model_mode,
                    ):
                        await queue.put(("event", event))
            except Exception as e:
                logger.error(f"Agent stream error: {e}")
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
                    yield ": keepalive\n\n"
                    continue
                if kind == "done":
                    break
                if kind == "error":
                    yield f"data: {json.dumps({'type': 'error', 'data': payload})}\n\n"
                    continue
                yield f"data: {json.dumps(payload, default=str)}\n\n"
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


# ── Resume a paused loop after a confirm/cancel (Phase B: confirm-in-loop) ───


class AgentConfirmRequest(BaseModel):
    run_id: str                      # from the confirmation_required event
    approved: bool                   # True = execute the held action, False = cancel
    edited_sql: str | None = None    # optional edited SQL for a DB write


@router.post("/confirm")
async def confirm_agent_action(request: AgentConfirmRequest):
    """Resume an agentic loop that paused for confirmation. Executes (or cancels) the
    held action, then CONTINUES the loop — streaming the rest of the reasoning timeline
    over SSE, identical in shape to /run/stream."""
    from app.services.agentic_loop import AgenticLoop

    logger.info(f"✅ Agent confirm: run={request.run_id[:8]} approved={request.approved}")

    async def event_stream():
        queue: asyncio.Queue = asyncio.Queue()

        async def producer():
            try:
                async with AsyncSessionLocal() as db:
                    loop = AgenticLoop()
                    async for event in loop.resume_stream(
                        run_id=request.run_id,
                        approved=request.approved,
                        edited_sql=request.edited_sql,
                        db=db,
                    ):
                        await queue.put(("event", event))
            except Exception as e:
                logger.error(f"Agent resume error: {e}")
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
                    yield ": keepalive\n\n"
                    continue
                if kind == "done":
                    break
                if kind == "error":
                    yield f"data: {json.dumps({'type': 'error', 'data': payload})}\n\n"
                    continue
                yield f"data: {json.dumps(payload, default=str)}\n\n"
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


# ── Export an answer to a connected tool (feat #4) ───────────────────────────

class AgentExportRequest(BaseModel):
    answer: str
    target: str                 # "google_doc" | "slack" | "email"
    user_id: str
    title: str = "RAG Export"   # google_doc
    channel: str = ""           # slack
    to: str = ""                # email
    subject: str = "RAG Export" # email


class AgentExportResponse(BaseModel):
    success: bool
    target: str
    detail: str
    data: dict | list | str | None = None


@router.post("/export", response_model=AgentExportResponse)
async def export_answer(
    request: AgentExportRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """Export an answer to Google Docs, Slack, or email via the MCP write tools."""
    from app.config.settings import get_settings
    from app.integrations.oauth.token_store import TokenStore
    from app.integrations.mcp.security import check_write_rate_limit
    from app.api.v1.endpoints.mcp import _find_tool_for_action

    if not request.answer.strip():
        return AgentExportResponse(success=False, target=request.target, detail="Nothing to export.")

    check_write_rate_limit(request.user_id, f"export_{request.target}", "write_destructive")

    settings = get_settings()
    key = settings.oauth_encryption_key or settings.db_encryption_key
    token_store = TokenStore(key)
    provider = {"google_doc": "docs", "slack": "slack", "email": "gmail"}.get(request.target)
    if not provider:
        return AgentExportResponse(success=False, target=request.target, detail=f"Unknown target '{request.target}'.")

    oauth_provider = {"docs": "google", "gmail": "google", "slack": "slack"}[provider]
    token = await token_store.get_valid_access_token(request.user_id, oauth_provider, db)
    if not token:
        return AgentExportResponse(
            success=False, target=request.target,
            detail=f"Connect your {oauth_provider} account first (Integrations page).",
        )

    try:
        if request.target == "google_doc":
            create = await _find_tool_for_action("docs", "create_document").execute(
                "create_document", {"title": request.title}, token)
            if not create.success:
                return AgentExportResponse(success=False, target=request.target, detail=create.error or "create failed")
            doc_id = (create.data or {}).get("documentId") if isinstance(create.data, dict) else None
            if doc_id:
                await _find_tool_for_action("docs", "append_text").execute(
                    "append_text", {"document_id": doc_id, "text": request.answer}, token)
            return AgentExportResponse(success=True, target=request.target,
                                       detail="Exported to Google Doc.", data=create.data)

        if request.target == "slack":
            res = await _find_tool_for_action("slack", "send_message").execute(
                "send_message", {"channel": request.channel or "general", "text": request.answer}, token)
            return AgentExportResponse(success=res.success, target=request.target,
                                       detail="Posted to Slack." if res.success else (res.error or "failed"), data=res.data)

        # email
        res = await _find_tool_for_action("gmail", "send_email").execute(
            "send_email", {"to": request.to, "subject": request.subject, "body": request.answer}, token)
        return AgentExportResponse(success=res.success, target=request.target,
                                   detail="Emailed." if res.success else (res.error or "failed"), data=res.data)
    except PermissionError as e:
        return AgentExportResponse(success=False, target=request.target, detail=str(e))
    except Exception as e:
        logger.error(f"Export failed: {e}")
        return AgentExportResponse(success=False, target=request.target, detail=str(e)[:200])


# ── Long-term user memory (feat #3) ──────────────────────────────────────────

class MemoryAddRequest(BaseModel):
    user_id: str
    content: str


class MemoryItem(BaseModel):
    id: str
    content: str
    created_at: str


@router.post("/memory")
async def add_memory(request: MemoryAddRequest, db: AsyncSession = Depends(get_db_session)):
    """Store a salient fact for a user (recalled into future answers)."""
    from app.services.memory_service import MemoryService
    try:
        mem = await MemoryService().add(db, request.user_id, request.content)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "id": mem.id}


@router.get("/memory", response_model=list[MemoryItem])
async def list_memory(user_id: str, db: AsyncSession = Depends(get_db_session)):
    from app.services.memory_service import MemoryService
    rows = await MemoryService().list(db, user_id)
    return [MemoryItem(id=r.id, content=r.content, created_at=r.created_at.isoformat()) for r in rows]


@router.delete("/memory/{memory_id}")
async def delete_memory(memory_id: str, user_id: str, db: AsyncSession = Depends(get_db_session)):
    from app.services.memory_service import MemoryService
    ok = await MemoryService().delete(db, user_id, memory_id)
    return {"ok": ok}


@router.get("/scrape/download")
async def download_scrape(path: str):
    """Serve a scraped CSV/XLSX for the result card's download buttons.

    `path` comes from the scrape_result payload we produced. It is confined to
    storage/scrapes/ — a traversal attempt (or any path outside that folder) is
    rejected rather than served, since this endpoint reads from disk.
    """
    from pathlib import Path as _P
    from fastapi import HTTPException
    from fastapi.responses import FileResponse

    root = _P("storage/scrapes").resolve()
    try:
        target = _P(path).resolve()
        target.relative_to(root)                      # raises if outside the sandbox
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid download path")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    media = ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
             if target.suffix.lower() == ".xlsx" else "text/csv")
    return FileResponse(str(target), media_type=media, filename=target.name)
