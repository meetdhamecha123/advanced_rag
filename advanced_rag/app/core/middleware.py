"""
FastAPI middleware for request ID injection, timing, and error handling.
Every request gets a unique ID for log correlation and tracing.
"""

import time
import uuid
from typing import Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from loguru import logger
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.exceptions import RAGBaseException


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Inject a unique request ID into every request for tracing."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4())[:8])
        request.state.request_id = request_id

        with logger.contextualize(request_id=request_id):
            response = await call_next(request)

        response.headers["X-Request-ID"] = request_id
        return response


class TimingMiddleware(BaseHTTPMiddleware):
    """Log request duration for performance monitoring."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        start_time = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start_time) * 1000

        response.headers["X-Process-Time-Ms"] = f"{duration_ms:.2f}"

        # Clean, readable log line
        method = request.method
        path = request.url.path
        status = response.status_code

        if duration_ms > 5000:
            logger.warning(f"⚠️  {method} {path} → {status} ({duration_ms:.0f}ms) SLOW")
        else:
            logger.info(f"{method} {path} → {status} ({duration_ms:.0f}ms)")

        return response


async def rag_exception_handler(request: Request, exc: RAGBaseException) -> JSONResponse:
    """Global handler for all RAG-specific exceptions."""
    logger.error(f"❌ {exc.error_code}: {exc.message} [{request.url.path}]")
    return JSONResponse(
        status_code=exc.status_code,
        content=exc.to_dict(),
    )


async def generic_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Catch-all for unhandled exceptions."""
    logger.exception(f"💥 Unhandled: {type(exc).__name__}: {exc} [{request.url.path}]")
    return JSONResponse(
        status_code=500,
        content={
            "error": "InternalServerError",
            "message": "An unexpected error occurred",
            "detail": str(exc) if hasattr(request.state, "request_id") else None,
        },
    )


class RateLimitHeadersMiddleware(BaseHTTPMiddleware):
    """
    Inject X-RateLimit-* headers on every response.
    
    Headers:
      - X-RateLimit-Remaining: number of available LLM keys
      - X-RateLimit-Total: total registered LLM keys
      - X-RateLimit-Status: healthy | degraded | exhausted
    
    The frontend uses these to show warnings when keys are running low.
    """

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        response = await call_next(request)

        try:
            from app.llm.gateway import LLMGateway
            gateway = LLMGateway.get_instance()
            available = gateway._key_pool.available_keys
            total = gateway._key_pool.total_keys

            response.headers["X-RateLimit-Remaining"] = str(available)
            response.headers["X-RateLimit-Total"] = str(total)

            if available == 0 and total > 0:
                response.headers["X-RateLimit-Status"] = "exhausted"
            elif available < total * 0.3:
                response.headers["X-RateLimit-Status"] = "degraded"
            else:
                response.headers["X-RateLimit-Status"] = "healthy"
        except Exception:
            pass  # Don't break responses if gateway isn't ready

        return response


def register_middleware(app: FastAPI) -> None:
    """Register all middleware on the FastAPI app."""
    # Middleware executes in reverse registration order (last registered = first to run).
    # Order: RequestID → Timing → RateLimit → Auth → Route handler
    app.add_middleware(TimingMiddleware)
    app.add_middleware(RateLimitHeadersMiddleware)
    app.add_middleware(RequestIDMiddleware)

    # Prometheus HTTP request/latency metrics (exposed at GET /metrics)
    from app.observability.prometheus import PrometheusMiddleware
    app.add_middleware(PrometheusMiddleware)

    # API key auth (only active when RAG_API_KEY is set)
    from app.core.auth import APIKeyAuthMiddleware
    app.add_middleware(APIKeyAuthMiddleware)

    app.add_exception_handler(RAGBaseException, rag_exception_handler)
    app.add_exception_handler(Exception, generic_exception_handler)
