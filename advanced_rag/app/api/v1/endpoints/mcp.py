"""
MCP Execute Endpoint — run MCP tool actions via API.

Provides:
  POST /mcp/execute       → Execute a single MCP tool action
  GET  /mcp/actions       → List all available MCP actions
  GET  /mcp/status/{id}   → Get execution status (for Phase 3 async workflows)
"""

import uuid
import time

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger

from app.db.database import get_db_session
from app.config.settings import get_settings


router = APIRouter(prefix="/mcp", tags=["mcp"])


# ── Request/Response Models ──────────────────────────────────────────────────

class MCPExecuteRequest(BaseModel):
    """Request to execute an MCP tool action."""
    provider: str               # "gmail", "drive", "sheets", "slack"
    action: str                 # "search_emails", "send_email", etc.
    params: dict = {}           # Action-specific parameters
    user_id: str = ""           # User email (for token lookup)


class MCPExecuteResponse(BaseModel):
    """Response from an MCP tool execution."""
    execution_id: str
    success: bool
    provider: str
    action: str
    data: dict | list | str | None = None
    error: str | None = None
    elapsed_ms: float


class MCPActionInfo(BaseModel):
    """Description of an available MCP action."""
    provider: str
    action: str
    description: str
    safety: str
    params: dict


class MCPActionsResponse(BaseModel):
    """List of all available MCP actions."""
    actions: list[MCPActionInfo]


# ── Provider Registry ────────────────────────────────────────────────────────

# Providers authenticated by a server-side API key (settings/.env) rather than a
# per-user OAuth token — the token gate is skipped for these.
_NO_AUTH_PROVIDERS = {"web"}


def _get_provider(provider_name: str):
    """Get an MCP provider instance by name."""
    if provider_name == "gmail":
        from app.integrations.providers.gmail.tools import GmailReadTool, GmailSendTool
        return {"read": GmailReadTool(), "send": GmailSendTool()}

    elif provider_name == "drive":
        from app.integrations.providers.drive.tools import DriveReadTool, DriveWriteTool
        return {"read": DriveReadTool(), "write": DriveWriteTool()}

    elif provider_name == "docs":
        from app.integrations.providers.docs.tools import DocsReadTool, DocsWriteTool
        return {"read": DocsReadTool(), "write": DocsWriteTool()}

    elif provider_name == "sheets":
        from app.integrations.providers.sheets.tools import SheetsReadTool, SheetsWriteTool
        return {"read": SheetsReadTool(), "write": SheetsWriteTool()}

    elif provider_name == "slack":
        from app.integrations.providers.slack.tools import SlackReadTool, SlackWriteTool
        return {"read": SlackReadTool(), "write": SlackWriteTool()}

    elif provider_name == "web":
        from app.integrations.providers.web.tools import WebSearchTool
        return {"read": WebSearchTool()}

    raise HTTPException(status_code=400, detail=f"Unknown provider: {provider_name}")


def _find_tool_for_action(provider_name: str, action: str):
    """Find the specific tool that handles a given action."""
    tools = _get_provider(provider_name)
    for tool in tools.values():
        available_actions = [a["action"] for a in tool.list_actions()]
        if action in available_actions:
            return tool

    all_actions = []
    for tool in tools.values():
        all_actions.extend([a["action"] for a in tool.list_actions()])
    raise HTTPException(
        status_code=400,
        detail=f"Unknown action '{action}' for provider '{provider_name}'. "
               f"Available: {all_actions}",
    )


# ── Action Catalog (built once, cached) ──────────────────────────────────────

_ACTION_CATALOG: str | None = None


def _build_action_catalog() -> str:
    """Build a text catalog of all MCP actions for LLM planner system prompts.

    Used by the unified Agent service to tell the planner which tools exist.
    """
    global _ACTION_CATALOG
    if _ACTION_CATALOG:
        return _ACTION_CATALOG

    lines = []
    for prov_name in ["gmail", "drive", "docs", "sheets", "slack", "web"]:
        try:
            tools = _get_provider(prov_name)
            for tool in tools.values():
                for a in tool.list_actions():
                    param_str = ", ".join(f'{k}: {v}' for k, v in a.get("params", {}).items())
                    lines.append(
                        f'  - {prov_name}.{a["action"]}({param_str}) '
                        f'[{a["safety"]}] — {a["description"]}'
                    )
        except Exception as e:
            logger.warning(f"⚠️ Failed to load MCP provider '{prov_name}': {e}")

    _ACTION_CATALOG = "\n".join(lines)
    return _ACTION_CATALOG


# ── Endpoints ────────────────────────────────────────────────────────────────

@router.post("/execute", response_model=MCPExecuteResponse)
async def execute_action(
    request: MCPExecuteRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Execute a single MCP tool action.

    Steps:
    1. Look up the user's OAuth token
    2. Find the correct tool for the action
    3. Execute the action
    4. Return the result

    For write/destructive actions, Phase 3 will add a confirmation gate here.
    """
    execution_id = str(uuid.uuid4())[:8]
    start = time.perf_counter()

    # Get OAuth token for user
    settings = get_settings()
    from app.integrations.oauth.token_store import TokenStore

    encryption_key = settings.oauth_encryption_key or settings.db_encryption_key
    if not encryption_key:
        raise HTTPException(status_code=500, detail="Encryption key not configured")

    token_store = TokenStore(encryption_key)

    # API-key providers (e.g. web search) don't use OAuth — skip the token gate.
    if request.provider in _NO_AUTH_PROVIDERS:
        access_token = ""
    else:
        # Map provider to OAuth provider name
        oauth_provider_map = {"gmail": "google", "drive": "google", "docs": "google", "sheets": "google", "slack": "slack"}
        oauth_provider = oauth_provider_map.get(request.provider, request.provider)

        # Get valid access token (auto-refreshes if expired)
        access_token = await token_store.get_valid_access_token(
            user_id=request.user_id,
            provider=oauth_provider,
            db=db,
        )

        if not access_token:
            raise HTTPException(
                status_code=401,
                detail=f"No OAuth connection found for user '{request.user_id}' with provider '{oauth_provider}'. "
                       f"Connect first via POST /api/v1/integrations/connect/{oauth_provider}",
            )

    # Find and execute the tool
    tool = _find_tool_for_action(request.provider, request.action)
    result = await tool.execute(
        action=request.action,
        params=request.params,
        access_token=access_token,
    )

    elapsed = (time.perf_counter() - start) * 1000

    logger.info(
        f"{'✅' if result.success else '❌'} MCP execute: "
        f"{request.provider}/{request.action} "
        f"({elapsed:.0f}ms)"
    )

    return MCPExecuteResponse(
        execution_id=execution_id,
        success=result.success,
        provider=result.provider,
        action=result.action,
        data=result.data,
        error=result.error,
        elapsed_ms=round(elapsed, 1),
    )


@router.get("/actions", response_model=MCPActionsResponse)
async def list_actions(
    provider: str = Query(default="", description="Filter by provider name"),
):
    """
    List all available MCP actions across all providers.

    Optionally filter by provider name.
    """
    all_actions = []

    # Collect from all known providers
    providers = ["gmail", "drive", "docs", "sheets", "slack"]  # All available providers
    if provider:
        providers = [provider]

    for prov_name in providers:
        try:
            tools = _get_provider(prov_name)
            for tool in tools.values():
                for action_info in tool.list_actions():
                    all_actions.append(MCPActionInfo(
                        provider=prov_name,
                        action=action_info["action"],
                        description=action_info["description"],
                        safety=action_info["safety"],
                        params=action_info.get("params", {}),
                    ))
        except Exception:
            pass  # Skip unavailable providers

    return MCPActionsResponse(actions=all_actions)


# ── Phase 3: Workflow + Confirmation Endpoints ───────────────────────────────

class MCPWorkflowRequest(BaseModel):
    """Request to execute a multi-step MCP workflow."""
    steps: list[dict]           # [{"provider": "gmail", "action": "search_emails", "params": {...}}]
    user_id: str                # User email for OAuth token lookup
    prompt: str = ""            # Original user prompt (for audit)


class MCPWorkflowResponse(BaseModel):
    """Response from a workflow execution."""
    execution_id: str
    status: str                 # pending, running, paused, completed, failed
    total_elapsed_ms: float
    steps: list[dict]
    pending_confirmation: dict | None = None


class MCPConfirmResponse(BaseModel):
    """Response from a confirm/cancel action."""
    execution_id: str
    confirmed: bool
    message: str


class MCPHistoryItem(BaseModel):
    """Single execution in history."""
    execution_id: str
    prompt: str
    status: str
    created_at: str
    completed_at: str


class MCPHistoryResponse(BaseModel):
    """Execution history for a user."""
    executions: list[MCPHistoryItem]


class MCPPendingResponse(BaseModel):
    """List of pending confirmations."""
    pending: list[dict]


@router.post("/workflow", response_model=MCPWorkflowResponse)
async def execute_workflow(
    request: MCPWorkflowRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """
    Execute a multi-step MCP workflow with confirmation gates.

    Steps are executed sequentially. READ_ONLY actions auto-execute.
    WRITE_DESTRUCTIVE actions pause for user confirmation via /mcp/confirm.

    Example:
        POST /mcp/workflow
        {
            "user_id": "user@gmail.com",
            "prompt": "Search my inbox and draft a reply",
            "steps": [
                {"provider": "gmail", "action": "search_emails", "params": {"query": "from:boss"}},
                {"provider": "gmail", "action": "draft_email", "params": {"to": "boss@co.com", "subject": "Re:", "body": "..."}}
            ]
        }
    """
    from app.integrations.mcp.orchestrator import MCPOrchestrator

    if not request.steps:
        raise HTTPException(status_code=400, detail="Workflow must have at least one step")

    settings = get_settings()
    if len(request.steps) > settings.mcp_max_workflow_steps:
        raise HTTPException(
            status_code=400,
            detail=f"Too many steps ({len(request.steps)}). Max: {settings.mcp_max_workflow_steps}",
        )

    orchestrator = MCPOrchestrator()
    result = await orchestrator.execute_workflow(
        steps=request.steps,
        user_id=request.user_id,
        db=db,
        prompt=request.prompt,
    )

    return MCPWorkflowResponse(
        execution_id=result.execution_id,
        status=result.status,
        total_elapsed_ms=round(result.total_elapsed_ms, 1),
        steps=[s.to_dict() for s in result.steps],
        pending_confirmation=result.pending_confirmation.to_dict() if result.pending_confirmation else None,
    )


@router.post("/confirm/{execution_id}", response_model=MCPConfirmResponse)
async def confirm_action(execution_id: str):
    """
    Confirm a pending destructive action.

    Called by the frontend when the user clicks [Confirm] on the confirmation modal.
    The workflow resumes and executes the paused action.
    """
    from app.integrations.mcp.confirmation_gate import get_confirmation_gate

    gate = get_confirmation_gate()
    confirmed = await gate.confirm(execution_id)

    if not confirmed:
        raise HTTPException(
            status_code=404,
            detail=f"No pending confirmation found for '{execution_id}'. "
                   f"It may have already been confirmed, rejected, or expired.",
        )

    return MCPConfirmResponse(
        execution_id=execution_id,
        confirmed=True,
        message="Action confirmed. Workflow will resume.",
    )


@router.post("/cancel/{execution_id}", response_model=MCPConfirmResponse)
async def cancel_action(execution_id: str):
    """
    Reject/cancel a pending destructive action.

    Called by the frontend when the user clicks [Cancel] on the confirmation modal.
    The workflow skips the paused action and completes.
    """
    from app.integrations.mcp.confirmation_gate import get_confirmation_gate

    gate = get_confirmation_gate()
    rejected = await gate.reject(execution_id)

    if not rejected:
        raise HTTPException(
            status_code=404,
            detail=f"No pending confirmation found for '{execution_id}'.",
        )

    return MCPConfirmResponse(
        execution_id=execution_id,
        confirmed=False,
        message="Action cancelled. Workflow will skip this step.",
    )


@router.get("/pending", response_model=MCPPendingResponse)
async def get_pending_confirmations():
    """
    List all currently pending confirmations.

    The frontend can poll this to show confirmation modals.
    """
    from app.integrations.mcp.confirmation_gate import get_confirmation_gate

    gate = get_confirmation_gate()
    await gate.cleanup_expired()  # Clean up old ones
    pending = await gate.get_all_pending()

    return MCPPendingResponse(pending=[p.to_dict() for p in pending])


@router.get("/history", response_model=MCPHistoryResponse)
async def get_execution_history(
    user_id: str = Query(..., description="User email"),
    limit: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db_session),
):
    """Get recent MCP execution history for a user."""
    from app.integrations.mcp.execution_store import ExecutionStore

    store = ExecutionStore()
    executions = await store.get_history(user_id, limit, db)

    return MCPHistoryResponse(
        executions=[
            MCPHistoryItem(
                execution_id=e["execution_id"],
                prompt=e.get("prompt", ""),
                status=e["status"],
                created_at=e.get("created_at", ""),
                completed_at=e.get("completed_at", ""),
            )
            for e in executions
        ]
    )


@router.get("/failures")
async def get_mcp_failures(
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db_session),
):
    """Failure-pattern view: recent failed MCP actions (tool, action, params, error) plus a
    per-action count — so the top real failures are visible instead of guessed at."""
    from collections import Counter
    from app.integrations.mcp.execution_store import ExecutionStore

    rows = await ExecutionStore().get_failures(limit=limit, db=db)
    summary = Counter(f"{r['provider']}.{r['action']}" for r in rows if r.get("provider"))
    return {"failures": rows, "summary": dict(summary.most_common())}


@router.get("/status/{execution_id}")
async def get_execution_status(
    execution_id: str,
    db: AsyncSession = Depends(get_db_session),
):
    """Get the current status of an execution."""
    from app.integrations.mcp.execution_store import ExecutionStore

    store = ExecutionStore()
    execution = await store.get(execution_id, db)

    if not execution:
        raise HTTPException(status_code=404, detail=f"Execution '{execution_id}' not found")

    return execution
