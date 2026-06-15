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

import time

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger

from app.db.database import get_db_session
from app.services.unified_agent_service import UnifiedAgentService


router = APIRouter(prefix="/agent", tags=["agent"])


class AgentRunRequest(BaseModel):
    prompt: str
    user_id: str = ""                       # required only if the plan needs an action
    document_ids: list[str] | None = None   # scope RAG to specific documents
    top_k: int = 10
    use_reasoning: bool = True
    dry_run: bool = False                    # preview actions without executing them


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
