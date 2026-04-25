"""
Pydantic schemas for Document API endpoints.
Strict validation on all inputs; clean serialization on outputs.
"""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field, ConfigDict


class DocumentUploadResponse(BaseModel):
    """Returned immediately after a file is accepted for processing."""

    model_config = ConfigDict(from_attributes=True)

    document_id: str
    name: str
    original_filename: str
    file_size: int
    mime_type: str
    status: str
    message: str = "Document accepted for processing"


class DocumentMetadata(BaseModel):
    """Full metadata view for a single document."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    original_filename: str
    file_size: int
    mime_type: str
    file_extension: Optional[str] = None
    status: str
    chunk_count: Optional[int] = None
    chunks_completed: Optional[int] = None   # live count during processing
    total_chunks: Optional[int] = None       # known after chunking starts
    page_count: Optional[int] = None
    title: Optional[str] = None
    author: Optional[str] = None
    language: Optional[str] = None
    word_count: Optional[int] = None
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    indexed_at: Optional[datetime] = None


class DocumentListResponse(BaseModel):
    """Paginated list of documents."""

    total: int
    page: int
    page_size: int
    documents: list[DocumentMetadata]


class DocumentDeleteResponse(BaseModel):
    """Returned after successful document deletion."""

    document_id: str
    message: str = "Document deleted successfully"
    removed_from_vector_store: bool = True
    removed_from_page_index: bool = True
    removed_from_metadata_db: bool = True


class BatchUploadResponse(BaseModel):
    """Returned after batch upload with per-file status."""

    total_files: int
    accepted: int
    rejected: int
    documents: list[DocumentUploadResponse] = []
    errors: list[dict] = []  # [{"filename": str, "error": str}]

