"""
Pydantic schemas for Chat (multi-turn) endpoints.
"""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field, ConfigDict


# ── Session Schemas ───────────────────────────────────────────────────────────

class ChatSessionCreate(BaseModel):
    """Create a new chat session."""
    title: str = Field(default="New Chat", max_length=512)
    document_id: Optional[str] = Field(
        default=None, description="Scope all queries in this session to a document"
    )


class ChatSessionResponse(BaseModel):
    """Chat session metadata."""
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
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
    document_id: Optional[str] = None
    messages: list[ChatMessageResponse]
    total_messages: int


# ── Chat Query Schemas ────────────────────────────────────────────────────────

class ChatQueryRequest(BaseModel):
    """Send a message in a chat session."""
    query: str = Field(..., min_length=1, max_length=4096, description="User message")
    top_k: int = Field(default=10, ge=1, le=50)
    use_reasoning: bool = True
    use_cache: bool = True
