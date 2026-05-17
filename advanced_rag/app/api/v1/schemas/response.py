"""
Pydantic schemas for RAG response objects.
Includes citations, cache hit info, and retrieval metadata.
"""

from typing import Optional, Any
from pydantic import BaseModel


class Citation(BaseModel):
    """Source attribution for a single retrieved chunk."""

    document_id: str = ""
    document_name: str = "Unknown"
    chunk_id: str = ""
    chunk_text: str = ""            # Full chunk text (new)
    page_number: Optional[int] = None
    score: float = 0.0
    text_snippet: str = ""          # Short snippet (legacy compat)


class RAGResponse(BaseModel):
    """Complete RAG answer with citations and debug metadata."""

    answer: str
    citations: list[Citation] = []
    query: str
    document_id: Optional[str] = None
    document_ids: Optional[list[str]] = None

    # ── Performance metadata ──────────────────────────────────────────────
    from_cache: bool = False
    retrieval_strategy: str = "hybrid"  # hybrid | page_index | cache
    retrieval_time_ms: Optional[float] = None
    generation_time_ms: Optional[float] = None
    total_time_ms: Optional[float] = None

    # ── Reasoning trace (optional debug) ─────────────────────────────────
    reasoning_trace: Optional[list[str]] = None
    sub_queries: Optional[list[str]] = None

    # ── Confidence scoring ────────────────────────────────────────────────
    confidence_score: Optional[float] = None        # 0.0 – 1.0
    confidence_level: Optional[str] = None          # "high" | "medium" | "low"
    hallucination_risk: Optional[str] = None        # "low" | "medium" | "high"
    confidence_reason: Optional[str] = None         # human-readable explanation

    # ── Agent thinking steps (for live thinking UI) ───────────────────────
    thinking_steps: Optional[list[dict]] = None     # agent pipeline trace


class CacheHit(BaseModel):
    """Metadata returned when a cache hit occurs."""

    cached: bool = True
    original_query: str
    similarity_score: float
    cached_at: str


class HealthResponse(BaseModel):
    """Health check response with component statuses."""

    status: str  # "healthy" | "degraded" | "unhealthy"
    version: str
    environment: str
    components: dict[str, Any]


class ErrorResponse(BaseModel):
    """Standard error response shape."""

    error: str
    message: str
    detail: Optional[str] = None
