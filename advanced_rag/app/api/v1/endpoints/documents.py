"""
Document management endpoints — full CRUD lifecycle.
Upload → Index → List → Get → Delete

Background processing uses asyncio.create_task() instead of FastAPI BackgroundTasks.
This means the task truly runs independently — not tied to the HTTP request lifecycle.
Stale "processing" docs are recovered automatically on server startup.
"""

import asyncio
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import quote

import aiofiles
from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, HTTPException
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, delete

from app.api.v1.schemas.document import (
    DocumentUploadResponse,
    DocumentMetadata,
    DocumentListResponse,
    DocumentDeleteResponse,
    BatchUploadResponse as DocumentUploadBatchResponse,
)
from app.config.constants import DocumentStatus
from app.config.settings import get_settings
from app.core.dependencies import get_db
from app.core.exceptions import DocumentNotFoundError
from app.db.models import Document
from app.utils.validators import validate_file
from app.vectorstore.qdrant_client import get_qdrant_client

router = APIRouter(prefix="/documents", tags=["Documents"])
settings = get_settings()

# ── Background Task Registry ─────────────────────────────────────────────────
# Stores references to background tasks to prevent garbage collection and
# ensure exceptions are properly logged (not silently swallowed).
_background_tasks: set[asyncio.Task] = set()


def _schedule_background_task(coro, *, name: str) -> asyncio.Task:
    """Schedule a background task with proper lifecycle management."""
    task = asyncio.create_task(coro, name=name)
    _background_tasks.add(task)

    def _on_done(t: asyncio.Task) -> None:
        _background_tasks.discard(t)
        if t.cancelled():
            logger.warning(f"Background task cancelled: {name}")
        elif exc := t.exception():
            logger.error(f"Background task failed: {name} — {exc}")
        else:
            logger.debug(f"Background task completed: {name}")

    task.add_done_callback(_on_done)
    return task


# ── Upload ────────────────────────────────────────────────────────────────────

@router.post(
    "/",
    response_model=DocumentUploadResponse,
    status_code=202,
    summary="Upload a document",
    description=(
        "Upload PDF, DOCX, XLSX, CSV, TXT, or image files for RAG indexing. "
        "File is saved immediately and vectorization runs as a true background task. "
        "Poll GET /{id} to check status: pending → processing → indexed."
    ),
)
async def upload_document(
    file: UploadFile = File(...),
    name: Optional[str] = Form(default=None, description="Optional display name"),
    db: AsyncSession = Depends(get_db),
) -> DocumentUploadResponse:
    """
    Accept a document upload and queue it for background vectorization.

    Status lifecycle:
      pending    → file saved, task queued
      processing → pipeline running (load, chunk, embed, store)
      indexed    → fully vectorized, ready to query
      failed     → error during processing (check error_message field)
    """

    # ── Validate file ─────────────────────────────────────────────────────
    file_bytes = await file.read()
    mime_type = validate_file(
        file_bytes=file_bytes,
        filename=file.filename or "unknown",
        max_size_bytes=settings.max_upload_size_mb * 1024 * 1024,
        allowed_mimes=settings.allowed_mime_types,
    )

    # ── Save to upload staging directory ──────────────────────────────────
    document_id = str(uuid.uuid4())
    upload_path = Path(settings.upload_dir) / document_id
    upload_path.mkdir(parents=True, exist_ok=True)
    file_path = upload_path / (file.filename or "upload")

    async with aiofiles.open(file_path, "wb") as f:
        await f.write(file_bytes)

    # ── Persist metadata in DB ────────────────────────────────────────────
    doc = Document(
        id=document_id,
        name=name or Path(file.filename or "upload").stem,
        original_filename=file.filename or "upload",
        file_size=len(file_bytes),
        mime_type=mime_type,
        file_extension=Path(file.filename or "").suffix.lower() or None,
        status=DocumentStatus.PENDING,
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)

    size_mb = round(len(file_bytes) / 1024 / 1024, 2)
    logger.info(f"📤 Uploaded: {doc.name} ({mime_type}, {size_mb}MB) → queued for vectorization")

    # ── Queue as TRUE background task (asyncio, not request-tied) ─────────
    # asyncio.create_task() runs independently of the HTTP request.
    # FastAPI BackgroundTasks run AFTER the response but are tied to the
    # worker process request slot — they can be dropped under load.
    # _schedule_background_task() stores the reference and adds a
    # done-callback so exceptions are logged (not silently swallowed).
    _schedule_background_task(
        _run_ingestion_pipeline(
            document_id=document_id,
            file_path=str(file_path),
            mime_type=mime_type,
            filename=doc.original_filename,
        ),
        name=f"ingest_{document_id}",
    )

    return DocumentUploadResponse(
        document_id=doc.id,
        name=doc.name,
        original_filename=doc.original_filename,
        file_size=doc.file_size,
        mime_type=doc.mime_type,
        status=doc.status,
    )


# ── Batch Upload ──────────────────────────────────────────────────────────────

@router.post(
    "/batch",
    response_model=DocumentUploadBatchResponse,
    status_code=202,
    summary="Upload multiple documents",
    description=(
        "Upload multiple files (PDF, DOCX, XLSX, CSV, TXT, images) in one request. "
        "Each file is validated independently — failures don't block others. "
        "All accepted files are queued for parallel background ingestion."
    ),
)
async def upload_batch(
    files: list[UploadFile] = File(..., description="Multiple files to upload"),
    db: AsyncSession = Depends(get_db),
) -> DocumentUploadBatchResponse:
    """
    Batch upload endpoint — processes multiple files in one HTTP request.

    For each file:
      1. Validate (size, MIME type)
      2. Save to staging directory
      3. Create DB record
      4. Queue background ingestion

    Returns per-file status: accepted files + rejected files with error details.
    """
    accepted: list[DocumentUploadResponse] = []
    errors: list[dict] = []

    for upload_file in files:
        filename = upload_file.filename or "unknown"
        try:
            # Read and validate
            file_bytes = await upload_file.read()
            mime_type = validate_file(
                file_bytes=file_bytes,
                filename=filename,
                max_size_bytes=settings.max_upload_size_mb * 1024 * 1024,
                allowed_mimes=settings.allowed_mime_types,
            )

            # Save to staging
            document_id = str(uuid.uuid4())
            upload_path = Path(settings.upload_dir) / document_id
            upload_path.mkdir(parents=True, exist_ok=True)
            file_path = upload_path / filename

            async with aiofiles.open(file_path, "wb") as f:
                await f.write(file_bytes)

            # Create DB record
            doc = Document(
                id=document_id,
                name=Path(filename).stem,
                original_filename=filename,
                file_size=len(file_bytes),
                mime_type=mime_type,
                file_extension=Path(filename).suffix.lower() or None,
                status=DocumentStatus.PENDING,
            )
            db.add(doc)
            await db.commit()
            await db.refresh(doc)

            # Queue background ingestion
            _schedule_background_task(
                _run_ingestion_pipeline(
                    document_id=document_id,
                    file_path=str(file_path),
                    mime_type=mime_type,
                    filename=filename,
                ),
                name=f"batch_ingest_{document_id}",
            )

            size_mb = round(len(file_bytes) / 1024 / 1024, 2)
            logger.info(f"📤 Batch: {filename} ({mime_type}, {size_mb}MB) → queued")

            accepted.append(DocumentUploadResponse(
                document_id=doc.id,
                name=doc.name,
                original_filename=doc.original_filename,
                file_size=doc.file_size,
                mime_type=doc.mime_type,
                status=doc.status,
            ))

        except Exception as e:
            logger.warning(f"Batch upload failed for {filename}: {e}")
            errors.append({"filename": filename, "error": str(e)})

    return DocumentUploadBatchResponse(
        total_files=len(files),
        accepted=len(accepted),
        rejected=len(errors),
        documents=accepted,
        errors=errors,
    )


# ── Background Ingestion Task ─────────────────────────────────────────────────

async def _run_ingestion_pipeline(
    document_id: str,
    file_path: str,
    mime_type: str,
    filename: str,
) -> None:
    """
    Dispatch ingestion: hand off to the durable ARQ queue when Redis is
    configured, otherwise run inline (original behaviour). All existing call
    sites (upload, batch, startup recovery) get durability with no change.
    """
    try:
        from app.workers.queue import enqueue_ingestion
        if await enqueue_ingestion(document_id, file_path, mime_type, filename):
            logger.info(f"📨 Queued ingestion via ARQ: {filename} [{document_id[:8]}]")
            return
    except Exception as e:
        logger.debug(f"ARQ enqueue unavailable ({e}); running inline")
    await _run_ingestion_pipeline_inline(document_id, file_path, mime_type, filename)


async def _run_ingestion_pipeline_inline(
    document_id: str,
    file_path: str,
    mime_type: str,
    filename: str,
) -> None:
    """
    True async background task — runs the full ingestion pipeline.

    Runs on the asyncio event loop independently of any HTTP request.
    Progress tracked in SQLite: pending → processing → indexed/failed.

    Safe for 500+ page documents:
    - Embeds in batches of 200 chunks
    - Upserts to Qdrant per-batch
    - Never holds all vectors in RAM
    """
    from app.pipelines.ingestion.pipeline import IngestionPipeline
    from app.db.database import AsyncSessionLocal

    logger.info(f"⚙️  Ingestion started: {filename} [{document_id[:8]}]")

    async with AsyncSessionLocal() as db:
        # Mark as processing
        result = await db.execute(
            select(Document).where(Document.id == document_id)
        )
        doc = result.scalar_one_or_none()

        if not doc:
            logger.error(f"Document {document_id} not found — skipping ingestion")
            return

        doc.status = DocumentStatus.PROCESSING
        doc.updated_at = datetime.now(timezone.utc)
        await db.commit()

    # ── Run pipeline (outside the DB session to avoid long-held locks) ────
    try:
        pipeline = IngestionPipeline()
        ingestion_result = await pipeline.ingest(
            document_id=document_id,
            file_path=file_path,
            mime_type=mime_type,
            filename=filename,
        )

        # ── Mark as indexed ───────────────────────────────────────────────
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Document).where(Document.id == document_id)
            )
            doc = result.scalar_one_or_none()
            if doc:
                doc.chunk_count = ingestion_result.get("chunks", 0)
                doc.page_count = ingestion_result.get("pages", 0)
                doc.status = DocumentStatus.INDEXED
                doc.indexed_at = datetime.now(timezone.utc)
                doc.updated_at = datetime.now(timezone.utc)
                doc.error_message = None
                await db.commit()

        chunks = ingestion_result.get('chunks', 0)
        pages = ingestion_result.get('pages', 0)
        logger.info(f"✅ Ingestion complete: {filename} → {chunks} chunks, {pages} pages")

    except Exception as e:
        logger.error(f"❌ Ingestion failed: {filename} → {e}")
        # ── Mark as failed with error message ─────────────────────────────
        try:
            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(Document).where(Document.id == document_id)
                )
                doc = result.scalar_one_or_none()
                if doc:
                    doc.status = DocumentStatus.FAILED
                    doc.error_message = str(e)[:1000]
                    doc.updated_at = datetime.now(timezone.utc)
                    await db.commit()
        except Exception as db_err:
            logger.error(f"Failed to persist error state: {db_err}")


# ── Startup Recovery ──────────────────────────────────────────────────────────

async def recover_stale_processing_documents() -> int:
    """
    On server startup, find any docs stuck in 'processing' state
    (caused by server restart mid-ingestion) and re-queue them.

    Called from main.py lifespan startup hook.
    Returns the number of documents recovered.
    """
    from app.db.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Document).where(
                Document.status.in_([DocumentStatus.PROCESSING, DocumentStatus.PENDING])
            )
        )
        stale_docs = result.scalars().all()

        if not stale_docs:
            return 0

        logger.warning(
            f"Found {len(stale_docs)} stale document(s) in processing/pending state. "
            f"Re-queueing for ingestion..."
        )

        recovered = 0
        for doc in stale_docs:
            # Find the file on disk
            upload_path = Path(settings.upload_dir) / doc.id
            if not upload_path.exists():
                logger.error(
                    f"Stale doc {doc.id} has no file on disk — marking failed"
                )
                doc.status = DocumentStatus.FAILED
                doc.error_message = "File not found on disk during recovery"
                await db.commit()
                continue

            files = list(upload_path.iterdir())
            if not files:
                doc.status = DocumentStatus.FAILED
                doc.error_message = "No files in upload directory during recovery"
                await db.commit()
                continue

            file_path = files[0]

            # Reset to pending before re-queueing
            doc.status = DocumentStatus.PENDING
            await db.commit()

            # Re-queue as a real background task
            _schedule_background_task(
                _run_ingestion_pipeline(
                    document_id=doc.id,
                    file_path=str(file_path),
                    mime_type=doc.mime_type,
                    filename=doc.original_filename,
                ),
                name=f"recover_{doc.id}",
            )

            logger.info(f"🔄 Re-queued: {doc.original_filename} [{doc.id[:8]}]")
            recovered += 1

        return recovered


async def _requeue_ingestion(doc: Document, reason: str) -> bool:
    """Reset a document to PENDING and re-queue its ingestion. Returns False when the
    original file is gone (the doc is marked FAILED instead — it can never be rebuilt).

    The caller owns the DB session/commit for `doc`; this only mutates + schedules.
    """
    try:
        file_path = _stored_file(doc.id, doc.original_filename)
    except HTTPException:
        logger.error(f"Cannot re-index {doc.id[:8]} — no file on disk. Marking failed.")
        doc.status = DocumentStatus.FAILED
        doc.error_message = f"{reason}, but the original file is missing on disk"
        return False

    doc.status = DocumentStatus.PENDING
    doc.chunks_completed = 0
    doc.error_message = None

    _schedule_background_task(
        _run_ingestion_pipeline(
            document_id=doc.id,
            file_path=str(file_path),
            mime_type=doc.mime_type,
            filename=doc.original_filename,
        ),
        name=f"reindex_{doc.id}",
    )
    logger.info(f"🔄 Re-indexing {doc.original_filename} [{doc.id[:8]}] — {reason}")
    return True


async def reconcile_indexed_documents() -> int:
    """Re-ingest documents that claim to be `indexed` but hold NO vectors in Qdrant.

    This closes a silent-failure gap. The vector store and the metadata DB are separate
    systems with no transaction between them, so they drift: recreating the collection
    (e.g. `ensure_collection`'s dimension-mismatch guard), wiping the Qdrant volume, or a
    stray delete removes the vectors while every document still shows a green "indexed"
    badge. Retrieval over those documents then returns nothing at all — no error, no
    warning, just empty answers.

    Runs at startup, after `ensure_collection`. Never raises: reconciliation is a
    best-effort repair and must not be able to block boot.
    """
    from app.db.database import AsyncSessionLocal
    from app.vectorstore.qdrant_manager import QdrantManager

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Document).where(Document.status == DocumentStatus.INDEXED)
        )
        docs = list(result.scalars().all())
        if not docs:
            return 0

        counts = await QdrantManager().count_by_documents([d.id for d in docs])
        orphaned = [d for d in docs if counts.get(d.id, 0) == 0]
        if not orphaned:
            logger.info(f"🔷 Vector reconciliation: {len(docs)} indexed document(s) OK")
            return 0

        logger.warning(
            f"⚠️  {len(orphaned)} document(s) marked 'indexed' have ZERO vectors in "
            f"Qdrant — re-indexing them now."
        )
        requeued = sum([await _requeue_ingestion(d, "vectors missing from Qdrant") for d in orphaned])
        await db.commit()
        return requeued


# ── List, Get, Download, Preview, Delete ─────────────────────────────────────


def _stored_file(document_id: str, original_filename: str | None) -> Path:
    """Resolve the ORIGINAL upload for a document.

    The upload dir is keyed by document_id, but it is not guaranteed to hold exactly one
    file (a re-upload, or a sidecar written next to the original, leaves more than one).
    `iterdir()` order is arbitrary, so picking files[0] could serve a DIFFERENT file under
    the document's declared mime type — which renders as a blank/garbled viewer rather
    than an error. Match the recorded filename first, and fall back to the largest file
    (the original always outweighs a sidecar) so the choice is at least deterministic.
    """
    upload_dir = Path(settings.upload_dir) / document_id
    if not upload_dir.exists():
        raise HTTPException(status_code=404, detail="File not found on disk")

    files = [f for f in upload_dir.iterdir() if f.is_file()]
    if not files:
        raise HTTPException(status_code=404, detail="No files in upload directory")

    if original_filename:
        exact = next((f for f in files if f.name == original_filename), None)
        if exact:
            return exact

    return max(files, key=lambda f: f.stat().st_size)

@router.get(
    "/status",
    summary="Check document status by name",
    description=(
        "Look up a document's current indexing status by its name. "
        "Useful to check if 'rag_types' is indexed, failed, or still processing."
    ),
)
async def get_document_status_by_name(
    name: str = Query(..., description="Document name, e.g. 'rag_types'"),
    db: AsyncSession = Depends(get_db),
):
    """
    Get the current status of a document by name.

    Returns:
      - status: pending | processing | indexed | failed
      - error_message: populated if status == failed
      - progress: human-readable message

    Example:
      GET /api/v1/documents/status?name=rag_types
    """
    result = await db.execute(
        select(Document)
        .where(Document.name == name)
        .order_by(Document.created_at.desc())
        .limit(1)
    )
    doc = result.scalar_one_or_none()

    if not doc:
        # Try partial match on original_filename
        result = await db.execute(
            select(Document)
            .where(Document.original_filename.contains(name))
            .order_by(Document.created_at.desc())
            .limit(1)
        )
        doc = result.scalar_one_or_none()

    if not doc:
        raise HTTPException(
            status_code=404,
            detail=f"No document found with name '{name}'. "
                   f"Use GET /api/v1/documents/ to see all documents."
        )

    status_messages = {
        DocumentStatus.PENDING:    "Document is queued for processing",
        DocumentStatus.PROCESSING: "Document is being vectorized (load → chunk → embed → store)",
        DocumentStatus.INDEXED:    "Document is fully indexed and ready to query",
        DocumentStatus.FAILED:     f"Ingestion failed: {doc.error_message}",
        DocumentStatus.DELETING:   "Document is being deleted",
    }

    return {
        "document_id": doc.id,
        "name": doc.name,
        "original_filename": doc.original_filename,
        "status": doc.status,
        "progress": status_messages.get(doc.status, doc.status),
        "chunk_count": doc.chunk_count,
        "page_count": doc.page_count,
        "error_message": doc.error_message,
        "created_at": doc.created_at,
        "indexed_at": doc.indexed_at,
    }


@router.post(
    "/{document_id}/retry",
    status_code=202,
    summary="Retry a failed document",
    description="Re-queue a failed document for ingestion without re-uploading the file.",
)
async def retry_document(
    document_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Re-trigger the ingestion pipeline for a document that previously failed."""
    result = await db.execute(select(Document).where(Document.id == document_id))
    doc = result.scalar_one_or_none()

    if not doc:
        raise DocumentNotFoundError(document_id)

    if doc.status == DocumentStatus.INDEXED:
        return {"message": "Document is already indexed", "document_id": document_id}

    if doc.status == DocumentStatus.PROCESSING:
        return {"message": "Document is already being processed", "document_id": document_id}

    # Find file on disk
    upload_path = Path(settings.upload_dir) / document_id
    if not upload_path.exists():
        raise HTTPException(status_code=404, detail="Original file not found on disk. Please re-upload.")

    files = list(upload_path.iterdir())
    if not files:
        raise HTTPException(status_code=404, detail="No file found in upload directory. Please re-upload.")

    # Reset status
    doc.status = DocumentStatus.PENDING
    doc.error_message = None
    doc.chunk_count = None
    doc.page_count = None
    doc.indexed_at = None
    await db.commit()

    # Re-queue ingestion
    _schedule_background_task(
        _run_ingestion_pipeline(
            document_id=doc.id,
            file_path=str(files[0]),
            mime_type=doc.mime_type,
            filename=doc.original_filename,
        ),
        name=f"retry_{doc.id}",
    )

    logger.info(f"🔄 Retry queued: {doc.name} [{document_id[:8]}]")
    return {
        "message": "Document re-queued for ingestion",
        "document_id": document_id,
        "name": doc.name,
        "status": "pending",
    }


@router.get(
    "/",
    response_model=DocumentListResponse,
    summary="List all documents",
)
async def list_documents(
    page: int = Query(default=1, ge=1), 
    page_size: int = Query(default=20, ge=1, le=100),
    status: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> DocumentListResponse:
    """List all documents with optional status filter and pagination."""

    query = select(Document)
    count_query = select(func.count()).select_from(Document)

    if status:
        query = query.where(Document.status == status)
        count_query = count_query.where(Document.status == status)

    total_result = await db.execute(count_query)
    total = total_result.scalar_one()

    query = query.order_by(Document.created_at.desc())
    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    documents = result.scalars().all()

    return DocumentListResponse(
        total=total,
        page=page,
        page_size=page_size,
        documents=[DocumentMetadata.model_validate(d) for d in documents],
    )


@router.get(
    "/{document_id}",
    response_model=DocumentMetadata,
    summary="Get document by ID",
)
async def get_document(
    document_id: str,
    db: AsyncSession = Depends(get_db),
) -> DocumentMetadata:
    """Retrieve full metadata for a specific document. Poll this to track indexing progress."""
    result = await db.execute(select(Document).where(Document.id == document_id))
    doc = result.scalar_one_or_none()

    if not doc:
        raise DocumentNotFoundError(document_id)

    return DocumentMetadata.model_validate(doc)


@router.get(
    "/{document_id}/download",
    summary="Download original document file",
)
async def download_document(
    document_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Serve the original uploaded file for download."""
    from fastapi.responses import FileResponse

    result = await db.execute(select(Document).where(Document.id == document_id))
    doc = result.scalar_one_or_none()

    if not doc:
        raise DocumentNotFoundError(document_id)

    return FileResponse(
        path=str(_stored_file(document_id, doc.original_filename)),
        filename=doc.original_filename,
        media_type=doc.mime_type or "application/octet-stream",
    )


@router.get(
    "/{document_id}/view",
    summary="View document inline (read-only)",
    description=(
        "Streams the original uploaded file with Content-Disposition: inline so the "
        "browser renders it natively (PDF viewer, image, etc.). Read-only access — "
        "the file cannot be edited, only viewed."
    ),
)
async def view_document(
    document_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Serve the document inline for browser-native rendering.

    - PDFs  → rendered by the browser's built-in PDF viewer
    - Images → displayed as <img> in an iframe
    - Text   → shown as plain text
    - Others → browser decides (may prompt download)

    The response header sets:
      Content-Disposition: inline         ← do NOT download, render in place
      X-Content-Type-Options: nosniff     ← security
      Cache-Control: private, max-age=300 ← cache for 5 min (read-only is safe)
    """
    from fastapi.responses import FileResponse

    result = await db.execute(select(Document).where(Document.id == document_id))
    doc = result.scalar_one_or_none()

    if not doc:
        raise DocumentNotFoundError(document_id)

    file_path = _stored_file(document_id, doc.original_filename)
    mime = doc.mime_type or "application/octet-stream"

    # RFC 6266: a filename with spaces/quotes must be escaped inside the quoted-string,
    # and non-ASCII needs the filename* form. Build both so "Q1 Report (final).pdf"
    # can't terminate the header early.
    ascii_name = (doc.original_filename or "document").replace('"', "'")
    disposition = f'inline; filename="{ascii_name}"'
    if not ascii_name.isascii():
        disposition += f"; filename*=UTF-8''{quote(doc.original_filename or 'document')}"

    return FileResponse(
        path=str(file_path),
        media_type=mime,
        headers={
            # inline = render in browser, not download
            "Content-Disposition": disposition,
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300",
            # Framing is governed by CSP frame-ancestors ALONE (below).
            #
            # There is deliberately NO X-Frame-Options header here. This used to send
            # "ALLOWALL", which is NOT a valid directive — the spec defines only DENY and
            # SAMEORIGIN. Chrome ignores an unrecognized value (with a console warning),
            # but Firefox and some Chromium builds fall back to DENY and refuse to frame
            # the response at all, which rendered the workspace PDF pane blank white.
            # Omitting the header is the correct way to ALLOW embedding.
            "Content-Security-Policy": "frame-ancestors *",
        },
    )


@router.get(
    "/{document_id}/preview",
    summary="Preview extracted text",
)
async def preview_document(
    document_id: str,
    page: Optional[int] = Query(default=None, ge=1, description="Specific page number"),
    db: AsyncSession = Depends(get_db),
):
    """View extracted text from a document (or a specific page)."""
    from app.page_index.page_store import PageStore

    result = await db.execute(select(Document).where(Document.id == document_id))
    doc = result.scalar_one_or_none()

    if not doc:
        raise DocumentNotFoundError(document_id)

    store = PageStore()

    if page:
        page_data = store.get_page(document_id, page)
        if not page_data:
            raise HTTPException(status_code=404, detail=f"Page {page} not found")
        return {
            "document_id": document_id,
            "page_number": page,
            "content": page_data.get("content", ""),
            "word_count": page_data.get("word_count", 0),
        }

    all_pages = store.get_pages(document_id)
    return {
        "document_id": document_id,
        "total_pages": len(all_pages),
        "pages": [
            {
                "page_number": p.get("page_number", i + 1),
                "word_count": p.get("word_count", 0),
                "content": (
                    p.get("content", "")[:500] + "..."
                    if len(p.get("content", "")) > 500
                    else p.get("content", "")
                ),
            }
            for i, p in enumerate(all_pages)
        ],
    }


@router.delete(
    "/{document_id}",
    response_model=DocumentDeleteResponse,
    summary="Delete a document",
)
async def delete_document(
    document_id: str,
    db: AsyncSession = Depends(get_db),
) -> DocumentDeleteResponse:
    """Delete a document from all stores: metadata DB, vector store, page index, and disk."""

    result = await db.execute(select(Document).where(Document.id == document_id))
    doc = result.scalar_one_or_none()

    if not doc:
        raise DocumentNotFoundError(document_id)

    # Remove from Qdrant + PageIndex
    qdrant_deleted = 0
    try:
        from app.pipelines.ingestion.pipeline import IngestionPipeline
        pipeline = IngestionPipeline()
        delete_result = await pipeline.delete_document(document_id)
        qdrant_deleted = delete_result.get("deleted_vectors", 0)
        logger.info(f"🗑️  Qdrant: deleted {qdrant_deleted} vectors for [{document_id[:8]}]")
    except Exception as e:
        logger.error(f"Pipeline delete failed for {document_id}: {e}", exc_info=True)
        # ── Fallback: try direct Qdrant delete ────────────────────────────
        try:
            from app.vectorstore.qdrant_manager import QdrantManager
            qdrant_mgr = QdrantManager()
            qdrant_deleted = await qdrant_mgr.delete_by_document(document_id)
            logger.info(f"🗑️  Qdrant fallback: deleted {qdrant_deleted} vectors for [{document_id[:8]}]")
        except Exception as e2:
            logger.error(f"Qdrant fallback delete also failed for {document_id}: {e2}", exc_info=True)

    # Invalidate cache entries
    try:
        from app.cache.cache_invalidator import CacheInvalidator
        CacheInvalidator().on_document_deleted(document_id)
    except Exception as e:
        logger.warning(f"Cache invalidation error: {e}")

    # Evict from warm cache
    try:
        from app.cache.warm_cache import DocumentWarmCache
        DocumentWarmCache().evict(document_id)
    except Exception:
        pass

    # Remove from DB
    await db.delete(doc)
    await db.commit()

    # Clean up uploaded files from disk
    upload_path = Path(settings.upload_dir) / document_id
    if upload_path.exists():
        import shutil
        shutil.rmtree(upload_path, ignore_errors=True)

    logger.info(f"🗑️  Deleted: {doc.name} [{document_id[:8]}] ({qdrant_deleted} vectors removed)")

    return DocumentDeleteResponse(document_id=document_id)


# ── Re-index ──────────────────────────────────────────────────────────────────

@router.post(
    "/{document_id}/reindex",
    summary="Re-run ingestion for a document",
    description=(
        "Deletes the document's existing vectors and re-runs the full ingestion "
        "pipeline from the original file on disk. Use when a document shows as "
        "'indexed' but returns nothing (its vectors are missing), or after changing "
        "the embedding model / chunking settings."
    ),
)
async def reindex_document(document_id: str, db: AsyncSession = Depends(get_db)):
    """Force a re-ingest of one document. Returns immediately; progress is tracked
    through the normal status field (pending → processing → indexed)."""
    result = await db.execute(select(Document).where(Document.id == document_id))
    doc = result.scalar_one_or_none()
    if not doc:
        raise DocumentNotFoundError(document_id)

    # Clear stale vectors first so a re-run can't leave BOTH old and new chunks behind
    # (chunk ids are fresh uuid4s on every run, so nothing would overwrite them).
    try:
        from app.vectorstore.qdrant_manager import QdrantManager
        removed = await QdrantManager().delete_by_document(document_id)
    except Exception as e:
        logger.warning(f"Could not clear old vectors for {document_id[:8]}: {e}")
        removed = 0

    queued = await _requeue_ingestion(doc, "manual re-index requested")
    await db.commit()

    if not queued:
        raise HTTPException(
            status_code=409,
            detail="Original file is missing on disk — this document cannot be re-indexed.",
        )
    return {
        "document_id": document_id,
        "status": "pending",
        "vectors_removed": removed,
        "detail": "Re-indexing started.",
    }


# ── Document Pre-Warming ──────────────────────────────────────────────────────

@router.post(
    "/{document_id}/warm",
    summary="Pre-warm document for fast retrieval",
    description=(
        "Pre-loads all chunks for a document into memory cache. "
        "Call this when the user selects a document — subsequent queries "
        "will use fast in-memory search (~10ms) instead of Qdrant (~1000ms). "
        "Cache auto-expires after 30 minutes of inactivity."
    ),
)
async def warm_document(document_id: str, db: AsyncSession = Depends(get_db)):
    """
    Pre-warm a document's chunks into the in-memory warm cache.

    This is called by the frontend when a user selects a document
    for chatting. It pre-fetches all chunks from Qdrant and
    pre-computes embeddings so queries are near-instant.
    """
    # Verify document exists and is indexed
    result = await db.execute(select(Document).where(Document.id == document_id))
    doc = result.scalar_one_or_none()

    if not doc:
        raise DocumentNotFoundError(document_id)

    if doc.status != DocumentStatus.INDEXED:
        return {
            "status": "not_ready",
            "document_id": document_id,
            "message": f"Document is {doc.status}, cannot warm yet.",
        }

    # Warm the document
    from app.cache.warm_cache import DocumentWarmCache
    cache = DocumentWarmCache()
    warm_result = await cache.warm(document_id)

    return warm_result


@router.get(
    "/warm/status",
    summary="Get warm cache status",
    description="Returns which documents are currently warmed in memory.",
)
async def warm_cache_status():
    """Get the current warm cache status."""
    from app.cache.warm_cache import DocumentWarmCache
    return DocumentWarmCache().stats()


@router.delete(
    "/all/purge",
    summary="Delete ALL documents, vectors, files, cache — full reset",
    description=(
        "⚠️ DANGER: This permanently deletes ALL documents, vectors, uploaded files, "
        "page index data, and cached responses. The system is fully reset to a clean state. "
        "Requires `confirm=true` query parameter to prevent accidental calls."
    ),
)
async def purge_all_documents(
    confirm: bool = Query(
        default=False,
        description="Must be set to true to confirm deletion"
    ),
    db: AsyncSession = Depends(get_db),
):
    """
    Full system reset — deletes everything:
    - All vectors from Qdrant collection
    - All document records from SQLite
    - All uploaded files from disk
    - All page index data
    - All semantic cache entries

    Usage:
        DELETE /api/v1/documents/all/purge?confirm=true
    """
    if not confirm:
        raise HTTPException(
            status_code=400,
            detail=(
                "This will DELETE ALL documents, vectors, and files permanently. "
                "Add ?confirm=true to proceed."
            ),
        )

    import shutil

    stats = {
        "documents_deleted": 0,
        "vectors_deleted": 0,
        "files_deleted": 0,
        "page_index_cleared": False,
        "cache_cleared": False,
        "errors": [],
    }

    # ── 1. Count documents ────────────────────────────────────────────────
    count_result = await db.execute(select(func.count()).select_from(Document))
    total_docs = count_result.scalar_one()

    # ── 2. Delete ALL vectors from Qdrant ─────────────────────────────────
    try:
        from app.vectorstore.qdrant_manager import QdrantManager
        qdrant = QdrantManager()
        client = await get_qdrant_client()

        # Get collection info before delete
        try:
            info = await client.get_collection(qdrant.collection_name)
            stats["vectors_deleted"] = info.points_count or 0
        except Exception:
            stats["vectors_deleted"] = 0

        # Delete and recreate collection (fastest way to purge all vectors)
        try:
            await client.delete_collection(qdrant.collection_name)
            await qdrant.ensure_collection()
            logger.info(f"🗑️  Qdrant: collection recreated ({stats['vectors_deleted']} vectors removed)")
        except Exception as e:
            stats["errors"].append(f"Qdrant purge: {e}")
            logger.error(f"Qdrant purge error: {e}")
    except Exception as e:
        stats["errors"].append(f"Qdrant init: {e}")

    # ── 3. Delete ALL page index data ─────────────────────────────────────
    try:
        page_index_dir = Path(settings.page_index_dir)
        if page_index_dir.exists():
            shutil.rmtree(page_index_dir, ignore_errors=True)
            page_index_dir.mkdir(parents=True, exist_ok=True)
            stats["page_index_cleared"] = True
            logger.info("🗑️  Page index: cleared")
    except Exception as e:
        stats["errors"].append(f"Page index: {e}")

    # ── 4. Delete ALL uploaded files ──────────────────────────────────────
    try:
        upload_dir = Path(settings.upload_dir)
        if upload_dir.exists():
            file_count = sum(1 for _ in upload_dir.iterdir()) if upload_dir.exists() else 0
            shutil.rmtree(upload_dir, ignore_errors=True)
            upload_dir.mkdir(parents=True, exist_ok=True)
            stats["files_deleted"] = file_count
            logger.info(f"🗑️  Uploads: {file_count} document folders removed")
    except Exception as e:
        stats["errors"].append(f"Uploads: {e}")

    # ── 5. Clear semantic cache ───────────────────────────────────────────
    try:
        cache_dir = Path(settings.cache_dir)
        if cache_dir.exists():
            shutil.rmtree(cache_dir, ignore_errors=True)
            cache_dir.mkdir(parents=True, exist_ok=True)
            stats["cache_cleared"] = True
            logger.info("🗑️  Cache: cleared")
    except Exception as e:
        stats["errors"].append(f"Cache: {e}")

    # ── 6. Delete ALL document records from SQLite ────────────────────────
    try:
        from app.db.models import ChatSession, ChatMessage
        await db.execute(delete(ChatMessage))
        await db.execute(delete(ChatSession))
        await db.execute(delete(Document))
        await db.commit()
        stats["documents_deleted"] = total_docs
        logger.info(f"🗑️  SQLite: {total_docs} document records + chat history deleted")
    except Exception as e:
        stats["errors"].append(f"SQLite: {e}")

    logger.warning(
        f"🔥 FULL PURGE COMPLETE: {total_docs} docs, "
        f"{stats['vectors_deleted']} vectors, {stats['files_deleted']} file folders"
    )

    return {
        "message": "All documents, vectors, files, and cache purged successfully",
        **stats,
    }
