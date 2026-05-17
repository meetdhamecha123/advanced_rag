"""
Health check endpoints — liveness and readiness probes.
Checks: FastAPI running | Qdrant reachable | SQLite accessible
"""

from fastapi import APIRouter
from loguru import logger

from app.api.v1.schemas.response import HealthResponse
from app.config.settings import get_settings

router = APIRouter(prefix="/health", tags=["Health"])
settings = get_settings()


@router.get("/", response_model=HealthResponse, summary="Liveness probe")
async def liveness() -> HealthResponse:
    """Returns 200 if the API process is running."""
    return HealthResponse(
        status="healthy",
        version=settings.app_version,
        environment=settings.environment,
        components={"api": "ok"},
    )


@router.get("/ready", response_model=HealthResponse, summary="Readiness probe")
async def readiness() -> HealthResponse:
    """
    Checks all critical dependencies before declaring the service ready.
    Returns 200 (healthy) or 503 (degraded/unhealthy).
    """
    components: dict = {}
    overall = "healthy"

    # ── Check SQLite ──────────────────────────────────────────────────────
    try:
        from app.db.database import engine
        async with engine.connect() as conn:
            await conn.execute(__import__("sqlalchemy").text("SELECT 1"))
        components["sqlite"] = "ok"
    except Exception as e:
        logger.warning(f"SQLite check failed: {e}")
        components["sqlite"] = f"error: {str(e)}"
        overall = "degraded"

    # ── Check Qdrant ──────────────────────────────────────────────────────
    try:
        from app.vectorstore.qdrant_client import get_qdrant_client
        client = await get_qdrant_client()
        await client.get_collections()
        components["qdrant"] = "ok"
    except Exception as e:
        logger.warning(f"Qdrant check failed: {e}")
        components["qdrant"] = f"error: {str(e)}"
        overall = "degraded"

    # ── Check LLM Gateway ──────────────────────────────────────────────────
    try:
        from app.llm.gateway import LLMGateway
        gateway = LLMGateway.get_instance()
        gw_health = gateway.get_health_status()

        available = gw_health.get("available_keys", 0)
        total = gw_health.get("total_keys", 0)

        if total == 0:
            components["llm_gateway"] = "warning: no API keys configured"
            if overall == "healthy":
                overall = "degraded"
        elif available == 0:
            components["llm_gateway"] = f"unhealthy: 0/{total} keys available"
            overall = "degraded"
        else:
            components["llm_gateway"] = f"ok: {available}/{total} keys available"

        # Report circuit breaker status
        for pname, pinfo in gw_health.get("providers", {}).items():
            cb = pinfo.get("circuit_breaker", {})
            cb_state = cb.get("state", "unknown")
            if cb_state == "open":
                components[f"circuit_{pname}"] = f"OPEN (tripped {cb.get('total_trips', 0)}x)"
            else:
                components[f"circuit_{pname}"] = cb_state

    except Exception as e:
        logger.warning(f"LLM Gateway check failed: {e}")
        components["llm_gateway"] = f"error: {str(e)}"
        if overall == "healthy":
            overall = "degraded"

    components["api"] = "ok"

    return HealthResponse(
        status=overall,
        version=settings.app_version,
        environment=settings.environment,
        components=components,
    )
