"""
Answer Synthesizer — generates the final grounded answer using Gemini.
Takes retrieved context chunks and produces a cited, structured response.
"""

import time
from typing import Optional, AsyncIterator

from loguru import logger

from app.llm.gemini_client import GeminiClient
from app.llm.prompt_manager import PromptManager
from app.pipelines.retrieval.hybrid_retriever import RetrievedChunk


class AnswerSynthesizer:
    """
    Generates grounded answers from retrieved context using Gemini.
    Supports both full responses and streaming.
    """

    def __init__(self):
        self.llm = GeminiClient()
        self.prompt_manager = PromptManager()

    async def synthesize(
        self,
        query: str,
        chunks: list[RetrievedChunk],
    ) -> str:
        """
        Generate a grounded answer from retrieved chunks.
        
        Args:
            query: User's question.
            chunks: Retrieved context chunks.
            
        Returns:
            Generated answer text with source citations.
        """
        if not chunks:
            return "No relevant documents were found for your query. Please upload documents first or rephrase your question."

        # Build context for the prompt
        chunk_dicts = self._chunks_to_dicts(chunks)
        system_prompt, user_prompt = self.prompt_manager.synthesis_prompt(
            query=query,
            chunks=chunk_dicts,
        )

        start = time.perf_counter()
        answer = await self.llm.generate(
            prompt=user_prompt,
            system_instruction=system_prompt,
        )
        elapsed_ms = (time.perf_counter() - start) * 1000

        logger.info(
            f"Answer synthesized in {elapsed_ms:.0f}ms",
            query=query[:80],
            context_chunks=len(chunks),
        )

        return answer

    async def synthesize_stream(
        self,
        query: str,
        chunks: list[RetrievedChunk],
    ) -> AsyncIterator[str]:
        """
        Stream a grounded answer chunk by chunk.
        
        Yields:
            Text chunks as they arrive from Gemini.
        """
        if not chunks:
            yield "No relevant documents were found for your query."
            return

        chunk_dicts = self._chunks_to_dicts(chunks)
        system_prompt, user_prompt = self.prompt_manager.synthesis_prompt(
            query=query,
            chunks=chunk_dicts,
        )

        async for text_chunk in self.llm.generate_stream(
            prompt=user_prompt,
            system_instruction=system_prompt,
        ):
            yield text_chunk

    def _chunks_to_dicts(self, chunks: list[RetrievedChunk]) -> list[dict]:
        """Convert RetrievedChunk objects to dicts for the prompt builder."""
        return [
            {
                "content": c.content,
                "source": c.metadata.get("source", c.document_id),
                "page_number": c.page_number,
                "document_id": c.document_id,
                "score": c.score,
            }
            for c in chunks
        ]
