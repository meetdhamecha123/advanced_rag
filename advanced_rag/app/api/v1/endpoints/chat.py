"""
Chat endpoints — multi-turn conversation with RAG.
Manages sessions, stores history, resolves follow-up references.
Supports multi-document scoping via document_ids.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query, HTTPException
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_db
from app.services.chat_service import ChatService
from app.api.v1.schemas.chat import (
    ChatSessionCreate,
    ChatSessionResponse,
    ChatSessionListResponse,
    ChatHistoryResponse,
    ChatMessageResponse,
    ChatQueryRequest,
)
from app.api.v1.schemas.response import RAGResponse

router = APIRouter(prefix="/chat", tags=["Chat"])


# ── Session Management ────────────────────────────────────────────────────────

@router.post(
    "/sessions",
    response_model=ChatSessionResponse,
    status_code=201,
    summary="Create a new chat session",
)
async def create_session(
    request: ChatSessionCreate,
    db: AsyncSession = Depends(get_db),
):
    """Start a new multi-turn conversation. Optionally scope to multiple documents."""
    service = ChatService()
    session = await service.create_session(
        db=db,
        title=request.title,
        document_ids=request.document_ids,
    )

    return ChatSessionResponse(
        id=session.id,
        title=session.title,
        document_ids=session.document_ids or None,
        document_id=session.document_id,  # backward compat
        created_at=session.created_at,
        updated_at=session.updated_at,
    )


@router.get(
    "/sessions",
    response_model=ChatSessionListResponse,
    summary="List all chat sessions",
)
async def list_sessions(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """List all chat sessions, most recent first."""
    service = ChatService()
    sessions, total = await service.list_sessions(db, page, page_size)
    return ChatSessionListResponse(
        total=total,
        page=page,
        page_size=page_size,
        sessions=[
            ChatSessionResponse(
                id=s.id,
                title=s.title,
                document_ids=s.document_ids or None,
                document_id=s.document_id,
                created_at=s.created_at,
                updated_at=s.updated_at,
            )
            for s in sessions
        ],
    )


@router.get(
    "/sessions/{session_id}",
    response_model=ChatHistoryResponse,
    summary="Get chat history",
)
async def get_session_history(
    session_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Get full conversation history for a session."""
    service = ChatService()
    session = await service.get_session(db, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    messages = await service.get_history(db, session_id, limit=100)

    return ChatHistoryResponse(
        session_id=session.id,
        title=session.title,
        document_ids=session.document_ids or None,
        document_id=session.document_id,
        messages=[ChatMessageResponse.model_validate(m) for m in messages],
        total_messages=len(messages),
    )


@router.delete(
    "/sessions/{session_id}",
    summary="Delete a chat session",
)
async def delete_session(
    session_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Delete a session and all its messages."""
    service = ChatService()
    deleted = await service.delete_session(db, session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"message": "Session deleted", "session_id": session_id}


# ── Chat Query ────────────────────────────────────────────────────────────────

@router.post(
    "/sessions/{session_id}/messages",
    response_model=RAGResponse,
    summary="Send a message in a chat session",
    description="Send a follow-up message with full conversation context. "
                "Supports multi-document scoping via document_ids. "
                "The system resolves pronouns like 'it', 'that', 'compare them' automatically.",
)
async def chat_message(
    session_id: str,
    request: ChatQueryRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Send a message within an existing chat session.
    
    The system:
    1. Loads conversation history
    2. Rewrites the query to resolve references ("it", "that", "both")
    3. Runs the full RAG pipeline with the contextualized query
    4. Filters retrieval by document_ids (per-message or session-level)
    5. Saves both user and assistant messages
    
    Example flow:
    - Turn 1: "What is the revenue for 2024?" → Full answer
    - Turn 2: "And what about 2023?" → System resolves "what about" to revenue context
    - Turn 3: "Compare both years" → System understands "both years" = 2024 + 2023
    """
    service = ChatService()

    try:
        response = await service.chat(
            db=db,
            session_id=session_id,
            query=request.query,
            document_ids=request.document_ids,
            top_k=request.top_k,
            use_reasoning=request.use_reasoning,
            use_cache=request.use_cache,
        )
        return response
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


# ── Streaming Chat Query (SSE) ────────────────────────────────────────────────

@router.post(
    "/sessions/{session_id}/messages/stream",
    summary="Send a message with SSE streaming",
    description="Real-time streaming: thinking steps appear live, then answer streams token by token.",
)
async def chat_message_stream(
    session_id: str,
    request: ChatQueryRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    SSE streaming chat endpoint.

    Event types:
      event: thinking  → {"agent": "router", "step": "...", "icon": "🔀", ...}
      data: {"text": "..."} → answer token chunks
      event: done      → {"confidence_score": ..., "thinking_steps": [...], ...}
    """
    import json
    from fastapi.responses import StreamingResponse

    service = ChatService()

    async def sse_generator():
        try:
            async for event in service.chat_stream(
                db=db,
                session_id=session_id,
                query=request.query,
                document_ids=request.document_ids,
                top_k=request.top_k,
                use_reasoning=request.use_reasoning,
                model_mode=request.model_mode,
            ):
                event_type = event["type"]
                event_data = event["data"]

                if event_type == "thinking":
                    yield f"event: thinking\ndata: {json.dumps(event_data)}\n\n"
                elif event_type == "text":
                    yield f"data: {json.dumps({'text': event_data})}\n\n"
                elif event_type == "done":
                    yield f"event: done\ndata: {json.dumps(event_data)}\n\n"

        except ValueError as e:
            yield f"event: error\ndata: {json.dumps({'error': str(e)})}\n\n"
        except Exception as e:
            logger.error(f"SSE chat stream error: {e}")
            yield f"event: error\ndata: {json.dumps({'error': str(e)[:200]})}\n\n"

    return StreamingResponse(
        sse_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
