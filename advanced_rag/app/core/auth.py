"""
API Key Authentication Middleware.

When RAG_API_KEY is configured, every request must include a valid key via:
  - Header: X-API-Key: <key>
  - Header: Authorization: Bearer <key>

Health, docs, and OpenAPI endpoints are always excluded.
If RAG_API_KEY is empty/unset, all requests pass through (dev mode).
"""

import hmac
from typing import Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from loguru import logger
from starlette.middleware.base import BaseHTTPMiddleware

from app.config.settings import get_settings


class APIKeyAuthMiddleware(BaseHTTPMiddleware):
    """
    Validates API key on every request (when RAG_API_KEY is configured).

    Accepts the key via:
      - X-API-Key header
      - Authorization: Bearer <key>

    Excluded paths (health, docs) always pass through.
    """

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        settings = get_settings()

        # Auth disabled — pass through everything
        if not settings.rag_api_key:
            return await call_next(request)

        # Check if path is excluded from auth
        path = request.url.path.rstrip("/")
        for excluded in settings.auth_excluded_paths:
            if path == excluded.rstrip("/") or path.startswith(excluded.rstrip("/") + "/"):
                return await call_next(request)

        # Extract API key from request
        api_key = self._extract_api_key(request)

        if not api_key:
            logger.warning(
                f"Auth failed: missing API key [{request.method} {path}]",
            )
            return JSONResponse(
                status_code=401,
                content={
                    "error": "Unauthorized",
                    "message": "API key required. Provide via X-API-Key header or Authorization: Bearer <key>.",
                },
            )

        # Constant-time comparison to prevent timing attacks
        if not hmac.compare_digest(api_key, settings.rag_api_key):
            logger.warning(
                f"Auth failed: invalid API key [{request.method} {path}]",
            )
            return JSONResponse(
                status_code=403,
                content={
                    "error": "Forbidden",
                    "message": "Invalid API key.",
                },
            )

        return await call_next(request)

    @staticmethod
    def _extract_api_key(request: Request) -> str:
        """
        Extract API key from request headers.
        Checks X-API-Key first, then Authorization: Bearer.
        """
        # Method 1: X-API-Key header
        api_key = request.headers.get("X-API-Key", "")
        if api_key:
            return api_key

        # Method 2: Authorization: Bearer <key>
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            return auth_header[7:].strip()

        return ""
