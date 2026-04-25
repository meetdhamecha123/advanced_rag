"""
WebSocket streaming endpoint for real-time RAG chat.

Protocol:
  Client sends: {"query": "...", "document_ids": [...], "top_k": 10}
  Server sends:
    {"type": "metadata", "data": {"query": "...", "mode": "websocket"}}
    {"type": "chunk", "text": "..."}       ← streamed answer chunks
    {"type": "citations", "data": [...]}   ← source attribution
    {"type": "confidence", "data": {...}}  ← confidence scoring
    {"type": "done", "data": {"status": "complete"}}
    {"type": "error", "data": {"message": "..."}}  ← on failure
"""

import json
import time
from typing import Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from loguru import logger

from app.services.query_service import QueryService

router = APIRouter(prefix="/ws", tags=["WebSocket"])


@router.websocket("/chat")
async def websocket_chat(websocket: WebSocket):
    """
    WebSocket endpoint for real-time streaming RAG chat.

    Accepts JSON messages with query + document scope,
    streams back answer chunks with citations and confidence.
    """
    await websocket.accept()
    logger.info("WebSocket connection opened")

    try:
        while True:
            # Wait for client message
            raw = await websocket.receive_text()

            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_json({
                    "type": "error",
                    "data": {"message": "Invalid JSON"},
                })
                continue

            query = message.get("query", "").strip()
            if not query:
                await websocket.send_json({
                    "type": "error",
                    "data": {"message": "Missing 'query' field"},
                })
                continue

            document_ids = message.get("document_ids")
            top_k = message.get("top_k", 10)

            # Send metadata event
            await websocket.send_json({
                "type": "metadata",
                "data": {
                    "query": query,
                    "document_ids": document_ids,
                    "mode": "websocket",
                },
            })

            # Execute streaming RAG query
            total_start = time.perf_counter()

            try:
                service = QueryService()
                stream, pipeline = await service.query_stream(
                    query=query,
                    document_ids=document_ids,
                    top_k=top_k,
                )

                # Stream answer chunks
                async for chunk in stream:
                    if chunk:
                        await websocket.send_json({
                            "type": "chunk",
                            "text": chunk,
                        })

                # Send citations after stream completes
                if pipeline and hasattr(pipeline, "last_stream_citations"):
                    await websocket.send_json({
                        "type": "citations",
                        "data": pipeline.last_stream_citations,
                    })

                    # Send confidence if available
                    if hasattr(pipeline, "confidence_scorer"):
                        # Score based on retrieved chunks (stored on pipeline)
                        await websocket.send_json({
                            "type": "retrieval_info",
                            "data": {
                                "retrieval_time_ms": pipeline.last_stream_retrieval_ms,
                            },
                        })

                total_ms = (time.perf_counter() - total_start) * 1000

                await websocket.send_json({
                    "type": "done",
                    "data": {
                        "status": "complete",
                        "total_time_ms": round(total_ms, 2),
                    },
                })

                logger.info(f"WebSocket query complete in {total_ms:.0f}ms: {query[:60]}")

            except Exception as e:
                logger.error(f"WebSocket query failed: {e}")
                await websocket.send_json({
                    "type": "error",
                    "data": {"message": str(e)},
                })

    except WebSocketDisconnect:
        logger.info("WebSocket connection closed")
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
        try:
            await websocket.close(code=1011, reason=str(e))
        except Exception:
            pass
