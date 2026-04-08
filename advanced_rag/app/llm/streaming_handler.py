"""
SSE Streaming Handler — wraps Gemini async streaming for FastAPI.
Produces Server-Sent Events (SSE) compatible output for real-time responses.
Isolated from business logic for clean separation.
"""

import json
from typing import AsyncIterator, Optional

from fastapi.responses import StreamingResponse
from loguru import logger


class StreamingHandler:
    """
    Converts Gemini streaming output into FastAPI SSE format.
    Each chunk is sent as a Server-Sent Event with data payload.
    """

    @staticmethod
    async def create_sse_response(
        stream: AsyncIterator[str],
        metadata: Optional[dict] = None,
    ) -> StreamingResponse:
        """
        Create an SSE StreamingResponse from an async text stream.
        
        Args:
            stream: Async iterator yielding text chunks.
            metadata: Optional metadata to send as the first event.
            
        Returns:
            FastAPI StreamingResponse with SSE content type.
        """
        async def event_generator():
            # Send metadata as first event (if provided)
            if metadata:
                yield f"event: metadata\ndata: {json.dumps(metadata)}\n\n"

            # Stream content chunks
            try:
                async for chunk in stream:
                    if chunk:
                        data = json.dumps({"text": chunk})
                        yield f"data: {data}\n\n"
            except Exception as e:
                logger.error(f"Streaming error: {e}")
                error_data = json.dumps({"error": str(e)})
                yield f"event: error\ndata: {error_data}\n\n"

            # Send completion event
            yield f"event: done\ndata: {json.dumps({'status': 'complete'})}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @staticmethod
    async def collect_stream(stream: AsyncIterator[str]) -> str:
        """Collect all chunks from a stream into a single string."""
        parts = []
        async for chunk in stream:
            if chunk:
                parts.append(chunk)
        return "".join(parts)
