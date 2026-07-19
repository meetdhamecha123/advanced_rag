"""
Ingestion enqueue helper.

When REDIS_URL is configured, arq is installed, **and an ARQ worker is actually
running**, document ingestion is handed to a durable ARQ queue (survives API
restarts, retried on failure). Otherwise enqueue_ingestion() returns False and
the caller falls back to running ingestion inline as a background task.

BUG FIX (2026-07-05): Previously, having REDIS_URL set was enough for the
enqueue to succeed — even when no ARQ worker was consuming jobs. This caused
documents to get stuck in "pending" forever in local dev (uvicorn only, no
separate worker process). Now we check for a live worker heartbeat before
enqueuing.
"""

from loguru import logger


async def _arq_worker_alive(pool) -> bool:
    """Check whether at least one ARQ worker is alive by looking for heartbeat keys.

    ARQ workers write a health-check key ``arq:worker:<name>`` with a short TTL.
    If none exist, no worker is consuming jobs and we should not enqueue.
    """
    try:
        # arq's create_pool returns an ArqRedis, which IS the redis client — call it directly.
        # (The old code reached for pool._redis / pool.redis, neither of which exists, so it
        # raised AttributeError → returned False → the worker was never used.)
        redis = getattr(pool, "_redis", None) or getattr(pool, "redis", None) or pool
        # arq writes the worker heartbeat under "<queue_name>:health-check" — with the default
        # queue "arq:queue" that is "arq:queue:health-check". Match broadly so this holds across
        # arq versions / custom queue names (the old "arq:health-check:*" pattern never matched,
        # so every upload silently fell back to inline and the durable worker sat idle).
        for pattern in ("arq:*health-check*", "arq:health-check*", "arq:worker:*"):
            keys = await redis.keys(pattern)
            if keys:
                return True
        return False
    except Exception:
        return False


async def enqueue_ingestion(
    document_id: str, file_path: str, mime_type: str, filename: str
) -> bool:
    """Enqueue an ingestion job. Returns True if queued, False to run inline.

    Returns False (→ inline fallback) when:
      - REDIS_URL is not configured
      - arq is not installed
      - Redis is unreachable
      - No ARQ worker is running (the key fix for local dev)
    """
    from app.config.settings import get_settings

    url = getattr(get_settings(), "redis_url", None)
    if not url:
        return False
    try:
        from arq import create_pool
        from arq.connections import RedisSettings

        pool = await create_pool(RedisSettings.from_dsn(url))
        try:
            # ── Guard: only enqueue if a worker is alive ──────────────────
            if not await _arq_worker_alive(pool):
                logger.info(
                    "No ARQ worker detected (no heartbeat in Redis); "
                    "falling back to inline ingestion"
                )
                return False

            await pool.enqueue_job(
                "ingest_document_task", document_id, file_path, mime_type, filename
            )
        finally:
            await pool.close()
        return True
    except Exception as e:
        logger.warning(f"ARQ enqueue failed ({e}); running ingestion inline")
        return False
