"""
SQLAlchemy ORM models for document metadata storage.
Tracks the full lifecycle of every ingested document.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import String, Integer, Float, DateTime, Text, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Document(Base):
    """Stores metadata for every uploaded document."""

    __tablename__ = "documents"

    # ── Identity ─────────────────────────────────────────────────────────
    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)

    # ── File info ─────────────────────────────────────────────────────────
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)          # bytes
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    file_extension: Mapped[str] = mapped_column(String(16), nullable=True)

    # ── Processing metadata ───────────────────────────────────────────────
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )  # pending | processing | indexed | failed
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=True)      # final total
    chunks_completed: Mapped[int] = mapped_column(Integer, nullable=True, default=0)  # live
    total_chunks: Mapped[int] = mapped_column(Integer, nullable=True)     # known after chunking
    page_count: Mapped[int] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str] = mapped_column(Text, nullable=True)

    # ── Extracted metadata ────────────────────────────────────────────────
    title: Mapped[str] = mapped_column(String(512), nullable=True)
    author: Mapped[str] = mapped_column(String(256), nullable=True)
    language: Mapped[str] = mapped_column(String(16), nullable=True)
    word_count: Mapped[int] = mapped_column(Integer, nullable=True)

    # ── Timestamps ────────────────────────────────────────────────────────
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
    indexed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)

    # ── Indexes ───────────────────────────────────────────────────────────
    __table_args__ = (
        Index("ix_documents_status", "status"),
        Index("ix_documents_created_at", "created_at"),
        Index("ix_documents_mime_type", "mime_type"),
    )

    def __repr__(self) -> str:
        return f"<Document id={self.id} name={self.name} status={self.status}>"


class ChatSession(Base):
    """
    A chat session groups related multi-turn queries.
    Each session has a title, optional multi-document scope, and many messages.
    """

    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    title: Mapped[str] = mapped_column(String(512), default="New Chat")
    # Stores multiple document IDs as JSON array string: '["id1","id2"]'
    document_ids_json: Mapped[str] = mapped_column(Text, nullable=True)
    # Keep legacy column for backward compat (will be migrated)
    document_id: Mapped[str] = mapped_column(String(36), nullable=True)
    
    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_sessions_created_at", "created_at"),
        Index("ix_sessions_document_id", "document_id"),
    )

    @property
    def document_ids(self) -> list[str]:
        """Parse document_ids from JSON string."""
        import json
        if self.document_ids_json:
            try:
                return json.loads(self.document_ids_json)
            except (json.JSONDecodeError, TypeError):
                pass
        # Fallback: legacy single document_id
        if self.document_id:
            return [self.document_id]
        return []

    @document_ids.setter
    def document_ids(self, value: list[str] | None) -> None:
        """Store document_ids as JSON string."""
        import json
        if value:
            self.document_ids_json = json.dumps(value)
            # Also set legacy field to first ID for backward compat
            self.document_id = value[0] if value else None
        else:
            self.document_ids_json = None
            self.document_id = None

    def __repr__(self) -> str:
        return f"<ChatSession id={self.id} title={self.title}>"


class ChatMessage(Base):
    """
    A single message in a chat session.
    Stores both user queries and assistant responses.
    """

    __tablename__ = "chat_messages"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # "user" | "assistant"
    content: Mapped[str] = mapped_column(Text, nullable=False)
    
    # Metadata (stored as text, parsed as needed)
    citations_json: Mapped[str] = mapped_column(Text, nullable=True)  # JSON string
    retrieval_time_ms: Mapped[float] = mapped_column(Float, nullable=True)
    generation_time_ms: Mapped[float] = mapped_column(Float, nullable=True)
    from_cache: Mapped[int] = mapped_column(Integer, default=0)  # 0=false, 1=true

    # Phase 3 — confidence scoring
    confidence_score: Mapped[float] = mapped_column(Float, nullable=True)
    confidence_level: Mapped[str] = mapped_column(String(16), nullable=True)  # HIGH/MEDIUM/LOW
    hallucination_risk: Mapped[str] = mapped_column(String(16), nullable=True)
    confidence_reason: Mapped[str] = mapped_column(Text, nullable=True)

    # Phase 3 — agent thinking steps (JSON array)
    thinking_steps_json: Mapped[str] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_messages_session_id", "session_id"),
        Index("ix_messages_created_at", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<ChatMessage id={self.id} role={self.role} session={self.session_id}>"


class OAuthToken(Base):
    """
    Encrypted OAuth2 token storage.

    Stores access_token and refresh_token encrypted via Fernet (AES-128-CBC).
    Each (user_id, provider) pair has exactly one row.
    """

    __tablename__ = "oauth_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(100), nullable=False)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)  # "google", "slack"
    access_token_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_token_encrypted: Mapped[str] = mapped_column(Text, nullable=True, default="")
    expires_at: Mapped[float] = mapped_column(Float, nullable=False)
    scopes: Mapped[str] = mapped_column(Text, nullable=True, default="[]")  # JSON list
    email: Mapped[str] = mapped_column(String(256), nullable=True, default="")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_oauth_user_provider", "user_id", "provider", unique=True),
    )


class MCPExecution(Base):
    """
    Tracks MCP workflow executions.

    Lifecycle: pending → running → paused → running → completed/failed
    """

    __tablename__ = "mcp_executions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    user_id: Mapped[str] = mapped_column(String(100), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=True, default="")
    workflow_plan: Mapped[str] = mapped_column(Text, nullable=True, default="[]")  # JSON
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )  # pending | running | paused | completed | failed
    result: Mapped[str] = mapped_column(Text, nullable=True)  # JSON

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_mcp_exec_user", "user_id"),
        Index("ix_mcp_exec_status", "status"),
        Index("ix_mcp_exec_created", "created_at"),
    )


class UserMemory(Base):
    """
    Long-term, cross-session memory: salient facts/preferences for a user.

    Each row stores a fact plus its dense embedding (JSON) for similarity recall.
    Recalled facts are injected into synthesis so the assistant stays personal
    across separate chat sessions.
    """

    __tablename__ = "user_memories"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    user_id: Mapped[str] = mapped_column(String(100), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding_json: Mapped[str] = mapped_column(Text, nullable=True)  # JSON float array
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_memory_user", "user_id"),
        Index("ix_memory_created", "created_at"),
    )


class MCPAuditLog(Base):
    """
    Audit log for every MCP action executed.

    Records who did what, when, and whether it was confirmed.
    """

    __tablename__ = "mcp_audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[str] = mapped_column(String(36), nullable=False)
    user_id: Mapped[str] = mapped_column(String(100), nullable=False)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    params_hash: Mapped[str] = mapped_column(String(64), nullable=True)  # SHA256 hash (privacy)
    confirmed: Mapped[int] = mapped_column(Integer, default=1)  # 0=rejected, 1=confirmed
    result_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_audit_user", "user_id"),
        Index("ix_audit_execution", "execution_id"),
        Index("ix_audit_created", "created_at"),
    )


class AgentSession(Base):
    """
    A persistent agent chat session.

    Replaces the browser localStorage approach so the same history is visible
    across every browser / Chrome profile that hits this backend.
    """

    __tablename__ = "agent_sessions"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    title: Mapped[str] = mapped_column(String(512), default="New chat")
    user_id: Mapped[str] = mapped_column(String(100), nullable=True, default="")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_agent_sessions_created", "created_at"),
        Index("ix_agent_sessions_user", "user_id"),
    )

    def __repr__(self) -> str:
        return f"<AgentSession id={self.id} title={self.title}>"


class AgentMessage(Base):
    """
    A single message within an agent chat session.

    Stores user queries and assistant responses.  Rich frontend-specific data
    (timelines, dashboard panels, options, achieved flag, error text) is
    serialized into ``extras_json`` so the backend stays schema-light while the
    frontend can round-trip all the data it needs.
    """

    __tablename__ = "agent_messages"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # "user" | "assistant"
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # JSON blob: { timeline, dashboard, options, achieved, error }
    extras_json: Mapped[str] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_agent_messages_session", "session_id"),
        Index("ix_agent_messages_created", "created_at"),
    )
