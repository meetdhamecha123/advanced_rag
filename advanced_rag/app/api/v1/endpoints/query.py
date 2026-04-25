"""
Query endpoint — full RAG pipeline.
Supports both standard JSON responses and SSE streaming.
Supports multi-document filtering via document_ids.
"""

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from loguru import logger

from app.api.v1.schemas.query import QueryRequest, StreamQueryRequest
from app.api.v1.schemas.response import RAGResponse
from app.services.query_service import QueryService
from app.llm.streaming_handler import StreamingHandler
from app.core.exceptions import LLMError

router = APIRouter(prefix="/query", tags=["Query"])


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
        stream, pipeline = await service.query_stream(
            query=request.query,
            document_ids=request.document_ids,
            top_k=request.top_k,
        )

        # Build a callback that returns citations after streaming completes
        def get_citations():
            if pipeline and hasattr(pipeline, "last_stream_citations"):
                return {
                    "citations": pipeline.last_stream_citations,
                    "retrieval_time_ms": pipeline.last_stream_retrieval_ms,
                }
            return None

        return await StreamingHandler.create_sse_response(
            stream=stream,
            metadata={
                "query": request.query,
                "document_ids": request.document_ids,
                "mode": "streaming",
            },
            citations_fn=get_citations,
        )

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

    stream, pipeline = await service.query_stream(
        query=request.query,
        document_ids=request.document_ids,
        top_k=request.top_k,
    )

    # Build a callback that returns citations after streaming completes
    def get_citations():
        if pipeline and hasattr(pipeline, "last_stream_citations"):
            return {
                "citations": pipeline.last_stream_citations,
                "retrieval_time_ms": pipeline.last_stream_retrieval_ms,
            }
        return None

    return await StreamingHandler.create_sse_response(
        stream=stream,
        metadata={
            "query": request.query,
            "document_ids": request.document_ids,
            "mode": "streaming",
        },
        citations_fn=get_citations,
    )
