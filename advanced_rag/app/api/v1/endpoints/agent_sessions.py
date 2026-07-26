"""
Agent Session endpoints — persistent chat history stored in SQLite.

Replaces the browser localStorage approach so the same conversation history
is visible across every browser / Chrome profile that connects to this backend.
"""

import json
import uuid
from typing import Optional
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, HTTPException
from loguru import logger
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, delete

from app.core.dependencies import get_db
from app.db.models import AgentSession, AgentMessage

router = APIRouter(prefix="/agent/sessions", tags=["Agent Sessions"])


# ── Pydantic Schemas ──────────────────────────────────────────────────────────

class AgentSessionCreate(BaseModel):
    # Optional client-generated id: the frontend creates the session id up front and
    # the backend ADOPTS it, so there's no temp-id→backend-id swap (which used to
    # orphan messages + per-session state when a send raced the create).
    id: Optional[str] = Field(default=None, max_length=36)
    title: str = Field(default="New chat", max_length=512)
    user_id: str = Field(default="", max_length=100)


class AgentSessionResponse(BaseModel):
    id: str
    title: str
    user_id: str = ""
    created_at: datetime
    updated_at: datetime
    message_count: int = 0


class AgentSessionListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    sessions: list[AgentSessionResponse]


class AgentMessagePayload(BaseModel):
    """A single message as sent/received by the frontend."""
    role: str  # "user" | "assistant"
    content: str = ""
    extras: Optional[dict] = None  # timeline, dashboard, options, achieved, error


class AgentMessageResponse(BaseModel):
    id: str
    session_id: str
    role: str
    content: str
    extras: Optional[dict] = None
    created_at: datetime


class SaveMessagesRequest(BaseModel):
    """Bulk-save all messages for a session (replace strategy)."""
    messages: list[AgentMessagePayload]


class AgentSessionDetailResponse(BaseModel):
    id: str
    title: str
    user_id: str = ""
    created_at: datetime
    updated_at: datetime
    messages: list[AgentMessageResponse]


class AgentSessionUpdate(BaseModel):
    title: Optional[str] = Field(default=None, max_length=512)


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post(
    "",
    response_model=AgentSessionResponse,
    status_code=201,
    summary="Create a new agent session",
)
async def create_session(
    request: AgentSessionCreate,
    db: AsyncSession = Depends(get_db),
):
    """Create a new agent chat session (idempotent when a client id is supplied)."""
    # Adopt the client-provided id when present; otherwise mint one.
    session_id = request.id or str(uuid.uuid4())

    # Idempotent: if this id already exists (e.g. save_messages upserted it first,
    # or a duplicate create fired), return the existing row instead of erroring.
    existing = (
        await db.execute(select(AgentSession).where(AgentSession.id == session_id))
    ).scalar_one_or_none()
    if existing:
        count = (
            await db.execute(
                select(func.count()).select_from(AgentMessage).where(AgentMessage.session_id == session_id)
            )
        ).scalar() or 0
        return AgentSessionResponse(
            id=existing.id,
            title=existing.title,
            user_id=existing.user_id or "",
            created_at=existing.created_at,
            updated_at=existing.updated_at,
            message_count=count,
        )

    session = AgentSession(
        id=session_id,
        title=request.title,
        user_id=request.user_id,
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    logger.info(f"Agent session created: {session.id}")
    return AgentSessionResponse(
        id=session.id,
        title=session.title,
        user_id=session.user_id or "",
        created_at=session.created_at,
        updated_at=session.updated_at,
        message_count=0,
    )


@router.get(
    "",
    response_model=AgentSessionListResponse,
    summary="List all agent sessions",
)
async def list_sessions(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """List all agent chat sessions, most recent first."""
    count_result = await db.execute(
        select(func.count()).select_from(AgentSession)
    )
    total = count_result.scalar_one()

    result = await db.execute(
        select(AgentSession)
        .order_by(AgentSession.updated_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    sessions = list(result.scalars().all())

    # Count messages per session
    session_ids = [s.id for s in sessions]
    msg_counts: dict[str, int] = {}
    if session_ids:
        for sid in session_ids:
            cnt_result = await db.execute(
                select(func.count()).select_from(AgentMessage)
                .where(AgentMessage.session_id == sid)
            )
            msg_counts[sid] = cnt_result.scalar_one()

    return AgentSessionListResponse(
        total=total,
        page=page,
        page_size=page_size,
        sessions=[
            AgentSessionResponse(
                id=s.id,
                title=s.title,
                user_id=s.user_id or "",
                created_at=s.created_at,
                updated_at=s.updated_at,
                message_count=msg_counts.get(s.id, 0),
            )
            for s in sessions
        ],
    )


@router.get(
    "/{session_id}",
    response_model=AgentSessionDetailResponse,
    summary="Get an agent session with messages",
)
async def get_session(
    session_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Get a session with all its messages."""
    result = await db.execute(
        select(AgentSession).where(AgentSession.id == session_id)
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    msg_result = await db.execute(
        select(AgentMessage)
        .where(AgentMessage.session_id == session_id)
        .order_by(AgentMessage.created_at.asc())
    )
    messages = list(msg_result.scalars().all())

    return AgentSessionDetailResponse(
        id=session.id,
        title=session.title,
        user_id=session.user_id or "",
        created_at=session.created_at,
        updated_at=session.updated_at,
        messages=[
            AgentMessageResponse(
                id=m.id,
                session_id=m.session_id,
                role=m.role,
                content=m.content,
                extras=json.loads(m.extras_json) if m.extras_json else None,
                created_at=m.created_at,
            )
            for m in messages
        ],
    )


@router.put(
    "/{session_id}",
    response_model=AgentSessionResponse,
    summary="Update an agent session",
)
async def update_session(
    session_id: str,
    request: AgentSessionUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Update session metadata (e.g., title)."""
    result = await db.execute(
        select(AgentSession).where(AgentSession.id == session_id)
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    if request.title is not None:
        session.title = request.title
    session.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(session)

    return AgentSessionResponse(
        id=session.id,
        title=session.title,
        user_id=session.user_id or "",
        created_at=session.created_at,
        updated_at=session.updated_at,
    )


@router.delete(
    "/{session_id}",
    summary="Delete an agent session",
)
async def delete_session(
    session_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Delete a session and all its messages."""
    result = await db.execute(
        select(AgentSession).where(AgentSession.id == session_id)
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    await db.execute(
        delete(AgentMessage).where(AgentMessage.session_id == session_id)
    )
    await db.delete(session)
    await db.commit()
    logger.info(f"Agent session deleted: {session_id}")
    return {"message": "Session deleted", "session_id": session_id}


@router.post(
    "/{session_id}/messages",
    summary="Save messages for an agent session",
)
async def save_messages(
    session_id: str,
    request: SaveMessagesRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Replace all messages in a session (full save from frontend).

    The frontend sends the entire messages array after each turn completes.
    We delete existing messages and insert the new set to stay in sync.
    """
    result = await db.execute(
        select(AgentSession).where(AgentSession.id == session_id)
    )
    session = result.scalar_one_or_none()
    if not session:
        # Upsert: the session row may not exist yet (client created it optimistically
        # and its create() call is still in flight or was lost). Create it here so a
        # completed turn's messages are NEVER dropped on a 404 race. Title comes from
        # the first user message so the history entry is meaningful.
        first_user = next((m for m in request.messages if m.role == "user"), None)
        session = AgentSession(
            id=session_id,
            title=(first_user.content[:60] if first_user and first_user.content else "New chat"),
        )
        db.add(session)
        await db.flush()

    # Delete existing messages
    await db.execute(
        delete(AgentMessage).where(AgentMessage.session_id == session_id)
    )

    # Insert new messages
    now = datetime.now(timezone.utc)
    for i, msg in enumerate(request.messages):
        extras_json = json.dumps(msg.extras) if msg.extras else None
        db_msg = AgentMessage(
            id=str(uuid.uuid4()),
            session_id=session_id,
            role=msg.role,
            content=msg.content,
            extras_json=extras_json,
            created_at=now,
        )
        db.add(db_msg)

    # Update session timestamp and auto-title
    session.updated_at = now
    first_user = next((m for m in request.messages if m.role == "user"), None)
    if session.title == "New chat" and first_user:
        session.title = first_user.content[:100]

    await db.commit()
    logger.info(
        f"Agent session {session_id}: saved {len(request.messages)} messages"
    )
    return {
        "message": "Messages saved",
        "session_id": session_id,
        "count": len(request.messages),
    }
