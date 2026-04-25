"""
Document Service — orchestrates the full document lifecycle.
Upload → Ingest → Index | Delete → Remove from stores → Invalidate cache.

⚠️  DEPRECATED / DEAD CODE:
    This class is defined but NEVER imported or called anywhere. The actual
    document lifecycle is handled inline in ``api/v1/endpoints/documents.py``
    via ``_run_ingestion_pipeline()`` and direct DB operations.

    TODO: Either route all endpoint logic through this service (recommended
    for testability & single-responsibility), or delete this file entirely
    to avoid confusion and drift.
"""

import warnings
warnings.warn(
    "DocumentService is defined but unused. See module docstring.",
    DeprecationWarning,
    stacklevel=2,
)

from pathlib import Path
from typing import Optional
from datetime import datetime, timezone

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.models import Document
from app.config.constants import DocumentStatus
from app.config.settings import get_settings
from app.pipelines.ingestion.pipeline import IngestionPipeline
from app.cache.cache_invalidator import CacheInvalidator


class DocumentService:
    """
    High-level document lifecycle management.
    Used by endpoints for business logic that spans multiple stores.
    """

    def __init__(self):
        self.settings = get_settings()
        self.ingestion_pipeline = IngestionPipeline()
        self.cache_invalidator = CacheInvalidator()

    async def process_document(
        self,
        document_id: str,
        file_path: str,
        mime_type: str,
        filename: str,
        db: AsyncSession,
    ) -> dict:
        """
        Full ingestion: load → chunk → embed → store → update metadata.
        Called as a background task after upload.
        """
        result = await db.execute(
            select(Document).where(Document.id == document_id)
        )
        doc = result.scalar_one_or_none()
        if not doc:
            logger.error(f"Document {document_id} not found for processing")
            return {"status": "error", "message": "Document not found"}

        doc.status = DocumentStatus.PROCESSING
        await db.commit()

        try:
            ingestion_result = await self.ingestion_pipeline.ingest(
                document_id=document_id,
                file_path=file_path,
                mime_type=mime_type,
                filename=filename,
            )

            doc.chunk_count = ingestion_result.get("chunks", 0)
            doc.page_count = ingestion_result.get("pages", 0)
            doc.status = DocumentStatus.INDEXED
            doc.indexed_at = datetime.now(timezone.utc)
            await db.commit()

            # Invalidate any cached responses for this document
            # (handles re-upload case)
            self.cache_invalidator.on_document_reuploaded(document_id)

            logger.info(
                "Document processed successfully",
                document_id=document_id,
                chunks=doc.chunk_count,
                pages=doc.page_count,
            )
            return ingestion_result

        except Exception as e:
            doc.status = DocumentStatus.FAILED
            doc.error_message = str(e)
            await db.commit()
            logger.error(f"Document processing failed: {document_id}", error=str(e))
            return {"status": "error", "message": str(e)}

    async def delete_document(
        self,
        document_id: str,
        db: AsyncSession,
    ) -> dict:
        """
        Full deletion: remove from Qdrant + PageIndex + cache + DB + files.
        """
        result = await db.execute(
            select(Document).where(Document.id == document_id)
        )
        doc = result.scalar_one_or_none()
        if not doc:
            return {"status": "not_found"}

        # Remove from vector stores
        try:
            await self.ingestion_pipeline.delete_document(document_id)
        except Exception as e:
            logger.warning(f"Partial vector cleanup: {e}")

        # Invalidate cache entries
        cache_invalidated = self.cache_invalidator.on_document_deleted(document_id)

        # Remove from DB
        await db.delete(doc)
        await db.commit()

        # Clean up files
        upload_path = Path(self.settings.upload_dir) / document_id
        if upload_path.exists():
            import shutil
            shutil.rmtree(upload_path, ignore_errors=True)

        logger.info(
            "Document deleted",
            document_id=document_id,
            cache_entries_invalidated=cache_invalidated,
        )

        return {
            "status": "deleted",
            "cache_entries_invalidated": cache_invalidated,
        }
