"""
Citation Builder — constructs source attribution from retrieved chunks.
Maps [Source N] references in the generated answer to actual documents.
"""

from typing import Optional

from app.pipelines.retrieval.hybrid_retriever import RetrievedChunk
from app.api.v1.schemas.response import Citation


class CitationBuilder:
    """
    Builds citations from retrieved chunks.
    Each chunk used in answer generation gets a Citation object
    with document ID, name, page number, and relevance score.
    """

    def build_citations(
        self,
        chunks: list[RetrievedChunk],
    ) -> list[Citation]:
        """
        Build citation objects from retrieved chunks.
        
        Args:
            chunks: Chunks that were used as context for generation.
            
        Returns:
            List of Citation objects with source attribution.
        """
        citations = []
        seen_ids: set[str] = set()

        for chunk in chunks:
            # Avoid duplicate citations for the same chunk
            if chunk.chunk_id in seen_ids:
                continue
            seen_ids.add(chunk.chunk_id)

            citations.append(Citation(
                document_id=chunk.document_id,
                document_name=chunk.metadata.get("source", chunk.document_id),
                chunk_id=chunk.chunk_id,
                page_number=chunk.page_number,
                score=round(chunk.score, 4),
                text_snippet=chunk.content[:200] + ("..." if len(chunk.content) > 200 else ""),
            ))

        return citations
