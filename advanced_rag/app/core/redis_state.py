"""
Optional Redis client for cross-worker shared state.

Gated by the REDIS_URL setting. When unset (or the redis library isn't
installed), get_redis() returns None and callers fall back to process-local
state — so single-worker dev keeps working with zero infrastructure, while
multi-worker deployments get shared state by just setting REDIS_URL.
"""

from typing import Optional

from loguru import logger

try:
    from redis import asyncio as aioredis  # redis>=5 ships asyncio under redis.asyncio
    _REDIS_LIB = True
except Exception:
    aioredis = None
    _REDIS_LIB = False

_client = None
_checked = False


def get_redis():
    """Return a shared async Redis client, or None if not configured/available."""
    global _client, _checked
    if _checked:
        return _client
    _checked = True

    from app.config.settings import get_settings

    url = getattr(get_settings(), "redis_url", None)
    if not url:
        return None
    if not _REDIS_LIB:
        logger.warning("REDIS_URL is set but the redis library is not installed")
        return None
    try:
        _client = aioredis.from_url(url, decode_responses=True)
        logger.info("🧰 Redis shared-state client initialized")
    except Exception as e:
        logger.warning(f"Redis init failed, using in-memory state: {e}")
        _client = None
    return _client


def reset() -> None:
    """Testing helper — forget the cached client."""
    global _client, _checked
    _client = None
    _checked = False
