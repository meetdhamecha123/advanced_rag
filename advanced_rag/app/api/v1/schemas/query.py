"""
Pydantic schemas for Query endpoints.
Supports single-turn Q&A, streaming, and document-scoped filtering.
"""

from typing import Optional
from pydantic import BaseModel, Field


class QueryRequest(BaseModel):
    """Standard (non-streaming) query request."""

    query: str = Field(..., min_length=1, max_length=4096, description="User question")
    document_id: Optional[str] = Field(
        default=None, description="Scope retrieval to a specific document"
    )
    top_k: int = Field(default=10, ge=1, le=50, description="Max chunks to retrieve")
    use_reasoning: bool = Field(
        default=True, description="Enable reasoning-first query decomposition"
    )
    use_cache: bool = Field(default=True, description="Check semantic cache first")
    stream: bool = Field(default=False, description="Enable SSE streaming")


class StreamQueryRequest(BaseModel):
    """Streaming query request (SSE)."""

    query: str = Field(..., min_length=1, max_length=4096)
    document_id: Optional[str] = None
    top_k: int = Field(default=10, ge=1, le=50)
    use_reasoning: bool = True
    use_cache: bool = True
