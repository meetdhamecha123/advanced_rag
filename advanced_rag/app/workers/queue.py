"""
Ingestion enqueue helper.

When REDIS_URL is configured and arq is installed, document ingestion is handed
to a durable ARQ queue (survives API restarts, retried on failure). Otherwise
enqueue_ingestion() returns False and the caller falls back to running ingestion
inline as a background task (the original behaviour).
"""

from loguru import logger


async def enqueue_ingestion(
    document_id: str, file_path: str, mime_type: str, filename: str
) -> bool:
    """Enqueue an ingestion job. Returns True if queued, False to run inline."""
    from app.config.settings import get_settings

    url = getattr(get_settings(), "redis_url", None)
    if not url:
        return False
    try:
        from arq import create_pool
        from arq.connections import RedisSettings

        pool = await create_pool(RedisSettings.from_dsn(url))
        try:
            await pool.enqueue_job(
                "ingest_document_task", document_id, file_path, mime_type, filename
            )
        finally:
            await pool.close()
        return True
    except Exception as e:
        logger.warning(f"ARQ enqueue failed ({e}); running ingestion inline")
        return False
