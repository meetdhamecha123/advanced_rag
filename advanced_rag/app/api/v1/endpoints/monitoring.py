"""
Metrics & LLM Health API — production monitoring endpoints.

Provides:
  - /metrics           → Global performance metrics (latency, success rates, etc.)
  - /llm/health        → Per-provider health with circuit breaker status
  - /llm/providers     → Provider configuration and status
"""

from fastapi import APIRouter
from loguru import logger

from app.llm.gateway import LLMGateway

router = APIRouter(tags=["Monitoring"])


@router.get("/metrics", summary="Performance metrics")
async def get_metrics() -> dict:
    """
    Get global performance metrics across all LLM providers.

    Returns:
      - Total request count, success/failure/rate-limit counts
      - Per-provider latency percentiles (p50, p95, p99)
      - Success/error rates per provider
      - Uptime
    """
    try:
        gateway = LLMGateway.get_instance()
        return gateway.get_metrics()
    except Exception as e:
        logger.warning(f"Metrics unavailable: {e}")
        return {"error": "Metrics unavailable", "detail": str(e)}


@router.get("/llm/health", summary="LLM provider health")
async def llm_health() -> dict:
    """
    Get per-provider health status including:
      - Key availability (available/total per provider)
      - Cooldown status per key
      - Circuit breaker state (CLOSED/OPEN/HALF_OPEN)
      - Circuit breaker trip count
    """
    try:
        gateway = LLMGateway.get_instance()
        health = gateway.get_health_status()
        
        # Determine overall LLM status
        available = health.get("available_keys", 0)
        total = health.get("total_keys", 0)
        
        if available == 0 and total > 0:
            status = "unhealthy"
        elif available < total:
            status = "degraded"
        else:
            status = "healthy"
        
        health["status"] = status
        return health
    except Exception as e:
        logger.warning(f"LLM health check failed: {e}")
        return {"status": "unknown", "error": str(e)}


@router.get("/llm/providers", summary="Provider configuration")
async def llm_providers() -> dict:
    """
    Get the current LLM provider configuration.

    Returns:
      - Provider priority order
      - Models configured per provider
      - Key counts
      - Circuit breaker configuration
    """
    try:
        gateway = LLMGateway.get_instance()
        health = gateway.get_health_status()
        
        providers = []
        for name, info in health.get("providers", {}).items():
            breaker = info.get("circuit_breaker", {})
            providers.append({
                "name": name,
                "model": info.get("model", "unknown"),
                "total_keys": info.get("total_keys", 0),
                "available_keys": info.get("available_keys", 0),
                "circuit_state": breaker.get("state", "unknown"),
                "total_trips": breaker.get("total_trips", 0),
            })
        
        return {
            "providers": providers,
            "is_available": gateway.is_available,
            "total_keys": gateway.total_keys,
        }
    except Exception as e:
        return {"error": str(e)}
