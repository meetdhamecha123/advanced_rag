"""
Custom exception hierarchy for the RAG system.
All exceptions inherit from RAGBaseException for unified error handling.
"""

from typing import Optional, Any


class RAGBaseException(Exception):
    """Base exception for all RAG system errors."""

    def __init__(
        self,
        message: str,
        detail: Optional[str] = None,
        status_code: int = 500,
        error_code: Optional[str] = None,
    ):
        self.message = message
        self.detail = detail
        self.status_code = status_code
        self.error_code = error_code or self.__class__.__name__
        super().__init__(self.message)

    def to_dict(self) -> dict[str, Any]:
        return {
            "error": self.error_code,
            "message": self.message,
            "detail": self.detail,
        }


# ─── Document Exceptions ────────────────────────────────────────────────────

class DocumentNotFoundError(RAGBaseException):
    """Raised when a document is not found."""
    def __init__(self, document_id: str):
        super().__init__(
            message=f"Document not found: {document_id}",
            status_code=404,
        )


class DocumentUploadError(RAGBaseException):
    """Raised when document upload fails."""
    def __init__(self, message: str, detail: Optional[str] = None):
        super().__init__(message=message, detail=detail, status_code=400)


class UnsupportedFileTypeError(RAGBaseException):
    """Raised when an unsupported file type is uploaded."""
    def __init__(self, mime_type: str):
        super().__init__(
            message=f"Unsupported file type detected: '{mime_type}'",
            detail=(
                f"Detected MIME type: '{mime_type}'. "
                "Supported types: PDF, DOCX, XLSX, PPTX, DOC, XLS, "
                "CSV, TXT, MD, PNG, JPG, TIFF, WEBP, GIF, BMP. "
                "If your file type is correct, try renaming with the right extension."
            ),
            status_code=415,
        )


class FileTooLargeError(RAGBaseException):
    """Raised when uploaded file exceeds size limit."""
    def __init__(self, size_mb: float, max_mb: int):
        super().__init__(
            message=f"File size ({size_mb:.1f} MB) exceeds limit ({max_mb} MB)",
            status_code=413,
        )


# ─── Pipeline Exceptions ────────────────────────────────────────────────────

class IngestionError(RAGBaseException):
    """Raised when document ingestion fails."""
    def __init__(self, message: str, detail: Optional[str] = None):
        super().__init__(message=message, detail=detail, status_code=500)


class ChunkingError(RAGBaseException):
    """Raised when text chunking fails."""
    def __init__(self, message: str, detail: Optional[str] = None):
        super().__init__(message=message, detail=detail, status_code=500)


class EmbeddingError(RAGBaseException):
    """Raised when embedding generation fails."""
    def __init__(self, message: str, detail: Optional[str] = None):
        super().__init__(message=message, detail=detail, status_code=500)


# ─── Retrieval Exceptions ───────────────────────────────────────────────────

class RetrievalError(RAGBaseException):
    """Raised when document retrieval fails."""
    def __init__(self, message: str, detail: Optional[str] = None):
        super().__init__(message=message, detail=detail, status_code=500)


class VectorStoreError(RAGBaseException):
    """Raised when vector store operations fail."""
    def __init__(self, message: str, detail: Optional[str] = None):
        super().__init__(message=message, detail=detail, status_code=500)


# ─── LLM Exceptions ─────────────────────────────────────────────────────────

class LLMError(RAGBaseException):
    """Raised when LLM call fails."""
    def __init__(self, message: str, detail: Optional[str] = None):
        super().__init__(message=message, detail=detail, status_code=502)


class LLMRateLimitError(LLMError):
    """Raised when LLM rate limit is hit."""
    def __init__(self, retry_after: Optional[int] = None):
        detail = f"Retry after {retry_after}s" if retry_after else None
        super().__init__(message="LLM rate limit exceeded", detail=detail)
        self.status_code = 429


class LLMTimeoutError(LLMError):
    """Raised when LLM call times out."""
    def __init__(self, timeout: int):
        super().__init__(
            message=f"LLM call timed out after {timeout}s",
            status_code=504,
        )


# ─── Cache Exceptions ───────────────────────────────────────────────────────

class CacheError(RAGBaseException):
    """Raised when cache operations fail."""
    def __init__(self, message: str, detail: Optional[str] = None):
        super().__init__(message=message, detail=detail, status_code=500)
