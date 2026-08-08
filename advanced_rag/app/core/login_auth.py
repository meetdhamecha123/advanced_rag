"""
Single-user login authentication — email + bcrypt password hash + short-lived JWT.

The app is single-tenant, so credentials live in the environment rather than a users
table: AUTH_EMAIL + AUTH_PASSWORD_HASH (bcrypt). Only the HASH is stored, never the
password, so leaking .env does not hand over the login.

Flow:
    POST /api/v1/auth/login  {email, password}  →  {access_token, expires_in}
    every other /api/v1 call →  Authorization: Bearer <token>

Tokens expire after AUTH_TOKEN_EXPIRE_HOURS (default 2). There is deliberately no
refresh token: on a two-hour window, re-entering the password is the simpler and safer
behaviour than a long-lived credential sitting in browser storage.

Always open (never require a token):
    /api/v1/auth/login          — you cannot authenticate to authenticate
    /api/v1/auth/status         — the login page asks whether auth is on
    /api/v1/health              — probes and container healthchecks
    /api/v1/integrations/callback/*  — OAuth providers redirect here with no header
    /docs, /redoc, /openapi.json
"""

from __future__ import annotations

import hmac
import time
from typing import Optional

import bcrypt
import jwt
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from loguru import logger
from starlette.middleware.base import BaseHTTPMiddleware

from app.config.settings import get_settings

_ALGORITHM = "HS256"


# ── Password hashing ──────────────────────────────────────────────────────────

def hash_password(password: str) -> str:
    """bcrypt hash for AUTH_PASSWORD_HASH. Used by scripts/make_password_hash.py."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Constant-time bcrypt check. False on any malformed hash rather than raising."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError) as e:
        logger.warning(f"Password verification failed on a malformed hash: {e}")
        return False


# ── Tokens ────────────────────────────────────────────────────────────────────

def create_access_token(email: str) -> tuple[str, int]:
    """Sign a JWT for `email`. Returns (token, expires_in_seconds)."""
    settings = get_settings()
    ttl = int(getattr(settings, "auth_token_expire_hours", 2)) * 3600
    now = int(time.time())
    payload = {"sub": email, "iat": now, "exp": now + ttl}
    token = jwt.encode(payload, settings.auth_jwt_secret, algorithm=_ALGORITHM)
    # PyJWT >= 2 returns str; older versions return bytes.
    if isinstance(token, bytes):
        token = token.decode("utf-8")
    return token, ttl


def decode_access_token(token: str) -> Optional[str]:
    """Return the email in a valid, unexpired token, else None. Never raises."""
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.auth_jwt_secret, algorithms=[_ALGORITHM])
        return payload.get("sub")
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError:
        return None


def authenticate(email: str, password: str) -> bool:
    """Check a login attempt against the configured single user."""
    settings = get_settings()
    configured_email = (settings.auth_email or "").strip().lower()
    configured_hash = (settings.auth_password_hash or "").strip()

    if not configured_email or not configured_hash:
        logger.error("Login attempted but AUTH_EMAIL / AUTH_PASSWORD_HASH are not set")
        return False

    # Compare the email in constant time too, so response timing can't be used to
    # discover whether an address is the valid one.
    email_ok = hmac.compare_digest((email or "").strip().lower(), configured_email)
    password_ok = verify_password(password or "", configured_hash)
    return email_ok and password_ok


# ── Middleware ────────────────────────────────────────────────────────────────

class LoginAuthMiddleware(BaseHTTPMiddleware):
    """Require a valid Bearer token on /api/v1/* once login auth is configured.

    Disabled (pass-through) when AUTH_EMAIL or AUTH_PASSWORD_HASH is empty, so local
    development without credentials keeps working exactly as before.
    """

    def __init__(self, app, api_prefix: str = "/api/v1"):
        super().__init__(app)
        self._prefix = api_prefix
        self._open = (
            f"{api_prefix}/auth/login",
            f"{api_prefix}/auth/status",
            f"{api_prefix}/health",
            f"{api_prefix}/integrations/callback",
        )

    async def dispatch(self, request: Request, call_next):
        settings = get_settings()

        if not (settings.auth_email and settings.auth_password_hash):
            return await call_next(request)

        path = request.url.path
        if not path.startswith(self._prefix) or path.startswith(self._open):
            return await call_next(request)
        if request.method == "OPTIONS":       # let CORS preflight through
            return await call_next(request)

        header = request.headers.get("authorization") or ""
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        # Browser navigations (an <iframe> PDF, an <a> download) cannot send headers,
        # so a token in the query string is accepted for those — same rationale as the
        # existing ?api_key= fallback.
        if not token:
            token = request.query_params.get("access_token", "")

        email = decode_access_token(token) if token else None
        if not email:
            return JSONResponse(
                {"detail": "Not authenticated or session expired"}, status_code=401
            )

        request.state.user_email = email
        return await call_next(request)
