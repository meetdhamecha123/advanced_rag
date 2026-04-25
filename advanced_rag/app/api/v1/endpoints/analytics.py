"""
Analytics endpoints — system overview, query stats, and document metrics.
Provides observability into RAG system usage and performance.
"""

from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, Depends
from loguru import logger
from pydantic import BaseModel
from sqlalchemy import select, func, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_db
from app.db.models import Document, ChatSession, ChatMessage
from app.config.constants import DocumentStatus
from app.config.settings import get_settings

router = APIRouter(prefix="/analytics", tags=["Analytics"])
settings = get_settings()


# ── Response schemas ──────────────────────────────────────────────────────────

class SystemOverview(BaseModel):
    """High-level system statistics."""

    total_documents: int
    indexed_documents: int
    processing_documents: int
    failed_documents: int
    total_chunks: int
    total_pages: int
    total_chat_sessions: int
    total_messages: int
    storage_bytes: int = 0


class QueryStats(BaseModel):
    """Query performance statistics."""

    total_queries: int                   # total assistant messages
    avg_retrieval_ms: Optional[float]
    avg_generation_ms: Optional[float]
    cache_hit_count: int
    cache_hit_rate: float                # 0.0 – 1.0
    queries_last_24h: int
    queries_last_7d: int


class DocumentAnalytics(BaseModel):
    """Per-document usage analytics."""

    document_id: str
    document_name: str
    status: str
    chunk_count: Optional[int]
    page_count: Optional[int]
    chat_sessions_using: int             # sessions that reference this doc
    total_queries: int                   # queries made against this doc


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get(
    "/overview",
    response_model=SystemOverview,
    summary="System overview",
    description="Get high-level statistics: document counts, chunk totals, session counts.",
)
async def get_overview(db: AsyncSession = Depends(get_db)) -> SystemOverview:
    """Aggregate system-wide metrics from SQLite."""

    # Document counts by status
    doc_counts = await db.execute(
        select(Document.status, func.count(Document.id))
        .group_by(Document.status)
    )
    status_map = dict(doc_counts.all())

    # Total chunks & pages
    aggregates = await db.execute(
        select(
            func.coalesce(func.sum(Document.chunk_count), 0),
            func.coalesce(func.sum(Document.page_count), 0),
        )
    )
    total_chunks, total_pages = aggregates.one()

    # Session & message counts
    session_count_result = await db.execute(select(func.count(ChatSession.id)))
    session_count = session_count_result.scalar() or 0

    message_count_result = await db.execute(select(func.count(ChatMessage.id)))
    message_count = message_count_result.scalar() or 0

    return SystemOverview(
        total_documents=sum(status_map.values()),
        indexed_documents=status_map.get(DocumentStatus.INDEXED, 0),
        processing_documents=status_map.get(DocumentStatus.PROCESSING, 0),
        failed_documents=status_map.get(DocumentStatus.FAILED, 0),
        total_chunks=total_chunks,
        total_pages=total_pages,
        total_chat_sessions=session_count,
        total_messages=message_count,
    )


@router.get(
    "/queries",
    response_model=QueryStats,
    summary="Query performance stats",
    description="Get aggregated query performance: avg latency, cache hit rate, volume.",
)
async def get_query_stats(db: AsyncSession = Depends(get_db)) -> QueryStats:
    """Compute query performance metrics from chat messages."""

    # Only count assistant messages (those are the actual RAG responses)
    total_result = await db.execute(
        select(func.count(ChatMessage.id)).where(ChatMessage.role == "assistant")
    )
    total_queries = total_result.scalar() or 0

    # Avg retrieval / generation time
    avg_result = await db.execute(
        select(
            func.avg(ChatMessage.retrieval_time_ms),
            func.avg(ChatMessage.generation_time_ms),
        ).where(ChatMessage.role == "assistant")
    )
    avg_retrieval, avg_generation = avg_result.one()

    # Cache hits
    cache_hit_result = await db.execute(
        select(func.count(ChatMessage.id))
        .where(ChatMessage.role == "assistant", ChatMessage.from_cache == 1)
    )
    cache_hits = cache_hit_result.scalar() or 0

    # Queries in last 24h
    now = datetime.now(timezone.utc)
    q24h_result = await db.execute(
        select(func.count(ChatMessage.id))
        .where(
            ChatMessage.role == "assistant",
            ChatMessage.created_at >= now - timedelta(hours=24),
        )
    )
    queries_24h = q24h_result.scalar() or 0

    # Queries in last 7 days
    q7d_result = await db.execute(
        select(func.count(ChatMessage.id))
        .where(
            ChatMessage.role == "assistant",
            ChatMessage.created_at >= now - timedelta(days=7),
        )
    )
    queries_7d = q7d_result.scalar() or 0

    return QueryStats(
        total_queries=total_queries,
        avg_retrieval_ms=round(avg_retrieval, 2) if avg_retrieval else None,
        avg_generation_ms=round(avg_generation, 2) if avg_generation else None,
        cache_hit_count=cache_hits,
        cache_hit_rate=round(cache_hits / total_queries, 3) if total_queries > 0 else 0.0,
        queries_last_24h=queries_24h,
        queries_last_7d=queries_7d,
    )


@router.get(
    "/documents/{document_id}",
    response_model=DocumentAnalytics,
    summary="Document analytics",
    description="Get usage analytics for a specific document.",
)
async def get_document_analytics(
    document_id: str,
    db: AsyncSession = Depends(get_db),
) -> DocumentAnalytics:
    """Per-document usage analytics."""

    # Get document
    doc_result = await db.execute(
        select(Document).where(Document.id == document_id)
    )
    doc = doc_result.scalar_one_or_none()
    if not doc:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail=f"Document {document_id} not found")

    # Count sessions that reference this document
    session_count_result = await db.execute(
        select(func.count(ChatSession.id)).where(
            ChatSession.document_id == document_id
        )
    )
    session_count = session_count_result.scalar() or 0

    # Also check sessions using document_ids_json
    json_session_result = await db.execute(
        select(func.count(ChatSession.id)).where(
            ChatSession.document_ids_json.contains(document_id)
        )
    )
    json_sessions = json_session_result.scalar() or 0

    # Count total queries in those sessions
    query_count_result = await db.execute(
        select(func.count(ChatMessage.id)).where(
            ChatMessage.role == "assistant",
            ChatMessage.session_id.in_(
                select(ChatSession.id).where(
                    (ChatSession.document_id == document_id)
                    | (ChatSession.document_ids_json.contains(document_id))
                )
            ),
        )
    )
    query_count = query_count_result.scalar() or 0

    return DocumentAnalytics(
        document_id=doc.id,
        document_name=doc.name,
        status=doc.status,
        chunk_count=doc.chunk_count,
        page_count=doc.page_count,
        chat_sessions_using=max(session_count, json_sessions),
        total_queries=query_count,
    )
