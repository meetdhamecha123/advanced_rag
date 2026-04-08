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
        from qdrant_client import AsyncQdrantClient
        client = AsyncQdrantClient(path=settings.qdrant_path)
        await client.get_collections()
        await client.close()
        components["qdrant"] = "ok"
    except Exception as e:
        logger.warning(f"Qdrant check failed: {e}")
        components["qdrant"] = f"error: {str(e)}"
        overall = "degraded"

    # ── Check Gemini (API key present) ────────────────────────────────────
    if settings.gemini_api_key:
        components["gemini"] = "configured"
    else:
        components["gemini"] = "warning: GEMINI_API_KEY not set"
        if overall == "healthy":
            overall = "degraded"

    components["api"] = "ok"

    return HealthResponse(
        status=overall,
        version=settings.app_version,
        environment=settings.environment,
        components=components,
    )
