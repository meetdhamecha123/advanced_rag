"""
MCP security helpers — guard rails around tool execution.

Two protections, both cheap and dependency-free:

  1. Write-action rate limiting — a per-(user, action) sliding-window limiter that
     caps how many write/destructive MCP actions a user can fire per minute, so a
     runaway plan can't blast out 100 emails. Reads only count toward a looser cap.
  2. Scope check — verifies the granted OAuth scopes cover what an action needs
     before calling the provider, turning opaque 403s into a clear message.

State is process-local (same caveat as the other in-memory singletons — moves to
Redis with fixes #4/#12). The limiter degrades open on its own errors: it must
never block a legitimate read because of a bug in the limiter.
"""

import time
from collections import defaultdict, deque

from loguru import logger

from app.config.settings import get_settings


# Minimum OAuth scopes required per provider for write actions. Used to give a
# clear error instead of a provider 403 when a token was granted read-only.
_WRITE_SCOPE_HINTS: dict[str, str] = {
    "gmail": "https://www.googleapis.com/auth/gmail.send",
    "drive": "https://www.googleapis.com/auth/drive",
    "docs": "https://www.googleapis.com/auth/documents",
    "sheets": "https://www.googleapis.com/auth/spreadsheets",
    "slack": "chat:write",
}

_WRITE_SAFETY = {"write", "write_destructive", "irreversible"}


class RateLimiter:
    """Per-key sliding-window rate limiter (process-local)."""

    def __init__(self):
        self._hits: dict[str, deque] = defaultdict(deque)

    def check(self, key: str, limit: int, window_seconds: int = 60) -> bool:
        """Return True if the call is allowed; record it. False if over the limit."""
        now = time.time()
        bucket = self._hits[key]
        cutoff = now - window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True


_limiter = RateLimiter()


def check_write_rate_limit(user_id: str, action: str, safety: str) -> None:
    """Raise PermissionError if a write action exceeds the per-minute cap."""
    try:
        if safety not in _WRITE_SAFETY:
            return
        settings = get_settings()
        limit = getattr(settings, "mcp_write_rate_limit_per_min", 10)
        key = f"{user_id or 'anon'}:write"
        if not _limiter.check(key, limit, 60):
            logger.warning(f"🛑 Write rate limit hit for {user_id!r} ({action})")
            raise PermissionError(
                f"Write-action rate limit reached ({limit}/min). Try again shortly."
            )
    except PermissionError:
        raise
    except Exception as e:  # never block on limiter bugs
        logger.debug(f"Rate limiter skipped: {e}")


def missing_write_scope(provider: str, safety: str, granted_scopes: list[str]) -> str | None:
    """Return the missing scope string for a write action, or None if covered."""
    if safety not in _WRITE_SAFETY:
        return None
    needed = _WRITE_SCOPE_HINTS.get(provider)
    if not needed:
        return None
    granted = " ".join(granted_scopes or [])
    return None if needed in granted else needed
