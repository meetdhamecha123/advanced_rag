"""
Pydantic schemas for Query endpoints.
Supports single-turn Q&A, streaming, and multi-document filtering.
"""

from typing import Optional
from pydantic import BaseModel, Field, model_validator


class QueryRequest(BaseModel):
    """Standard (non-streaming) query request with multi-document support."""

    query: str = Field(..., min_length=1, max_length=4096, description="User question")
    # ── Multi-document support ───────────────────────────────────────────
    # Preferred: pass a list of document IDs to scope retrieval
    document_ids: Optional[list[str]] = Field(
        default=None, description="Scope retrieval to specific documents (multi-select)"
    )
    # Backward compat: single document_id is normalized into document_ids
    document_id: Optional[str] = Field(
        default=None, description="[Deprecated] Single document scope — use document_ids instead"
    )
    top_k: int = Field(default=10, ge=1, le=50, description="Max chunks to retrieve")
    use_reasoning: bool = Field(
        default=True, description="Enable reasoning-first query decomposition"
    )
    use_cache: bool = Field(default=True, description="Check semantic cache first")
    stream: bool = Field(default=False, description="Enable SSE streaming")

    @model_validator(mode="after")
    def normalize_document_ids(self) -> "QueryRequest":
        """Normalize single document_id into document_ids list."""
        if self.document_id and not self.document_ids:
            self.document_ids = [self.document_id]
        return self


class StreamQueryRequest(BaseModel):
    """Streaming query request (SSE) with multi-document support."""

    query: str = Field(..., min_length=1, max_length=4096)
    document_ids: Optional[list[str]] = Field(
        default=None, description="Scope retrieval to specific documents"
    )
    document_id: Optional[str] = Field(
        default=None, description="[Deprecated] Single document scope — use document_ids"
    )
    top_k: int = Field(default=10, ge=1, le=50)
    use_reasoning: bool = True
    use_cache: bool = True

    @model_validator(mode="after")
    def normalize_document_ids(self) -> "StreamQueryRequest":
        """Normalize single document_id into document_ids list."""
        if self.document_id and not self.document_ids:
            self.document_ids = [self.document_id]
        return self
