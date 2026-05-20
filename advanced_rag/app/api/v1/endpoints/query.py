"""
Query endpoint — full RAG pipeline.
Supports both standard JSON responses and SSE streaming.
Supports multi-document filtering via document_ids.
"""

from fastapi import APIRouter
import json

from fastapi.responses import JSONResponse, StreamingResponse
from loguru import logger

from app.api.v1.schemas.query import QueryRequest, StreamQueryRequest
from app.api.v1.schemas.response import RAGResponse
from app.services.query_service import QueryService
from app.llm.streaming_handler import StreamingHandler
from app.core.exceptions import LLMError

router = APIRouter(prefix="/query", tags=["Query"])


def _agent_event_to_sse(event: dict) -> str:
    event_type = event.get("type", "message")
    data = event.get("data")

    if event_type == "thinking":
        return f"event: thinking\ndata: {json.dumps(data)}\n\n"
    if event_type == "text":
        return f"data: {json.dumps({'text': data})}\n\n"
    if event_type == "done":
        return f"event: done\ndata: {json.dumps(data)}\n\n"
    if event_type == "error":
        return f"event: error\ndata: {json.dumps(data)}\n\n"
    return f"event: {event_type}\ndata: {json.dumps(data)}\n\n"


def _streaming_response(events):
    async def sse_generator():
        try:
            async for event in events:
                yield _agent_event_to_sse(event)
        except Exception as e:
            logger.error(f"SSE query stream error: {e}")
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


@router.post(
    "/",
    response_model=RAGResponse,
    summary="Query documents (RAG)",
    description="Run a full RAG query: retrieval → reasoning → generation with citations. "
                "Supports multi-document filtering via document_ids.",
    responses={
        200: {"description": "RAG response with answer and citations"},
        502: {"description": "LLM service error"},
    },
)
async def query(request: QueryRequest):
    """
    Full RAG query endpoint.
    
    - Retrieves relevant chunks via hybrid search (dense + sparse)
    - Optionally decomposes complex queries into sub-queries
    - Generates a grounded answer using Gemini with source citations
    - Supports multi-document filtering via document_ids
    - Supports SSE streaming via stream=True
    """
    service = QueryService()

    # Streaming mode
    if request.stream:
        events = service.query_stream(
            query=request.query,
            document_ids=request.document_ids,
            top_k=request.top_k,
            use_reasoning=request.use_reasoning,
        )
        return _streaming_response(events)

    # Standard mode
    response = await service.query(
        query=request.query,
        document_ids=request.document_ids,
        top_k=request.top_k,
        use_reasoning=request.use_reasoning,
        use_cache=request.use_cache,
    )

    return response


@router.post(
    "/stream",
    summary="Stream query response (SSE)",
    description="Stream a RAG response using Server-Sent Events. "
                "Supports multi-document filtering via document_ids.",
)
async def query_stream(request: StreamQueryRequest):
    """Dedicated streaming endpoint for SSE clients."""
    service = QueryService()

    events = service.query_stream(
        query=request.query,
        document_ids=request.document_ids,
        top_k=request.top_k,
        use_reasoning=request.use_reasoning,
    )
    return _streaming_response(events)
