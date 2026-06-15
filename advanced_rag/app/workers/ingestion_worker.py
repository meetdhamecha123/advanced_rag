"""
ARQ worker for durable document ingestion.

Run alongside the API:

    arq app.workers.ingestion_worker.WorkerSettings

It consumes jobs enqueued by app.workers.queue.enqueue_ingestion and executes the
same ingestion pipeline the API uses inline — but durably: jobs survive an API
restart and are retried (max_tries) on transient failure. Document status is
still tracked in SQLite (pending → processing → indexed/failed).

This module imports arq at top level on purpose: it is only loaded by the arq
CLI, so the import never affects the API process.
"""

from arq.connections import RedisSettings
from loguru import logger

from app.config.settings import get_settings


async def ingest_document_task(
    ctx, document_id: str, file_path: str, mime_type: str, filename: str
) -> None:
    """ARQ task: run the real ingestion pipeline for one document."""
    # Import here so the API process never needs the worker module.
    from app.api.v1.endpoints.documents import _run_ingestion_pipeline_inline

    logger.info(f"📥 ARQ ingest job: {filename} [{document_id[:8]}]")
    await _run_ingestion_pipeline_inline(document_id, file_path, mime_type, filename)


async def startup(ctx) -> None:
    logger.info("🛠️  Ingestion worker started")


async def shutdown(ctx) -> None:
    logger.info("🛠️  Ingestion worker stopped")


def _redis_settings() -> RedisSettings:
    url = getattr(get_settings(), "redis_url", None) or "redis://localhost:6379/0"
    return RedisSettings.from_dsn(url)


class WorkerSettings:
    """arq WorkerSettings — referenced by `arq app.workers.ingestion_worker.WorkerSettings`."""

    functions = [ingest_document_task]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = _redis_settings()
    max_tries = 3
    job_timeout = 3600        # 1h — large documents
    keep_result = 3600
