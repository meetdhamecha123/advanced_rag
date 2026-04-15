"""
Pydantic schemas for Chat (multi-turn) endpoints.
Supports multi-document scoping via document_ids.
"""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field, ConfigDict, model_validator


# ── Session Schemas ───────────────────────────────────────────────────────────

class ChatSessionCreate(BaseModel):
    """Create a new chat session with optional multi-document scope."""
    title: str = Field(default="New Chat", max_length=512)
    document_ids: Optional[list[str]] = Field(
        default=None, description="Scope all queries in this session to these documents"
    )
    # Backward compat
    document_id: Optional[str] = Field(
        default=None, description="[Deprecated] Single doc scope — use document_ids"
    )

    @model_validator(mode="after")
    def normalize_document_ids(self) -> "ChatSessionCreate":
        """Normalize single document_id into document_ids list."""
        if self.document_id and not self.document_ids:
            self.document_ids = [self.document_id]
        return self


class ChatSessionResponse(BaseModel):
    """Chat session metadata with multi-document support."""
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    document_ids: Optional[list[str]] = None
    # Keep for backward compat in responses
    document_id: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class ChatSessionListResponse(BaseModel):
    """Paginated list of sessions."""
    total: int
    page: int
    page_size: int
    sessions: list[ChatSessionResponse]


# ── Message Schemas ───────────────────────────────────────────────────────────

class ChatMessageResponse(BaseModel):
    """A single chat message."""
    model_config = ConfigDict(from_attributes=True)

    id: str
    session_id: str
    role: str                          # "user" | "assistant"
    content: str
    retrieval_time_ms: Optional[float] = None
    generation_time_ms: Optional[float] = None
    from_cache: int = 0
    created_at: datetime


class ChatHistoryResponse(BaseModel):
    """Full chat history for a session."""
    session_id: str
    title: str
    document_ids: Optional[list[str]] = None
    document_id: Optional[str] = None  # Backward compat
    messages: list[ChatMessageResponse]
    total_messages: int


# ── Chat Query Schemas ────────────────────────────────────────────────────────

class ChatQueryRequest(BaseModel):
    """Send a message in a chat session with optional per-message document scope."""
    query: str = Field(..., min_length=1, max_length=4096, description="User message")
    document_ids: Optional[list[str]] = Field(
        default=None,
        description="Override session document scope for this query"
    )
    top_k: int = Field(default=10, ge=1, le=50)
    use_reasoning: bool = True
    use_cache: bool = True
