"""
Orchestration Stats Endpoint — Phase 4 observability API.

Endpoints:
  GET /api/v1/orchestration/stats    → real-time metrics snapshot
  GET /api/v1/orchestration/sessions → active sessions (for monitoring)
  GET /api/v1/orchestration/tools    → registered tools from manifest
"""

from fastapi import APIRouter
from loguru import logger

from app.orchestration.metrics import OrchestrationMetrics
from app.orchestration.session_manager import SessionManager
from app.tools.tool_registry import ToolRegistry

router = APIRouter(prefix="/orchestration", tags=["Orchestration"])


@router.get("/stats")
async def get_orchestration_stats():
    """
    Get real-time orchestration metrics snapshot.

    Returns counters accumulated since the last server start:
      - query totals (DAG vs linear, failed)
      - task totals (per-tool call + error rates)
      - wave latency percentiles (p50, p95)
    """
    metrics = OrchestrationMetrics.get_instance()
    snapshot = metrics.snapshot()

    logger.debug(f"Orchestration stats requested: {snapshot['queries']}")
    return {
        "status": "ok",
        "metrics": snapshot,
    }


@router.get("/sessions")
async def get_active_sessions():
    """
    List currently active orchestration sessions.

    An 'active' session means a query is currently executing.
    Normal load: 0-2 sessions. High load: more concurrent sessions.
    """
    mgr = SessionManager.get_instance()
    active = mgr.list_active()

    return {
        "active_count": len(active),
        "sessions": [
            {
                "session_id": s.session_id,
                "query": s.query[:60],
                "elapsed_ms": round(s.elapsed_ms, 1),
                "status": s.status,
                "is_dag": s.is_dag,
                "task_count": s.task_count,
            }
            for s in active
        ],
    }


@router.get("/tools")
async def list_registered_tools():
    """
    List all tools registered in tool_manifest.json.

    Useful for verifying the tool registry is loaded correctly and
    for understanding which tools are available for routing.
    """
    registry = ToolRegistry()
    specs = registry.list_tools()

    return {
        "total": len(specs),
        "tools": [
            {
                "tool_id": s.tool_id,
                "action": s.action,
                "service": s.service,
                "description": s.description,
                "tags": s.tags,
                "auth_required": s.auth_required,
                "timeout_ms": s.timeout_ms,
            }
            for s in specs
        ],
    }
