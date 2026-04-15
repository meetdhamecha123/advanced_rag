"""
Page Index Retriever — vectorless full-page retrieval using BM25 scoring.
Completely Qdrant-independent. Handles queries needing long context 
that chunking would destroy (e.g., "summarize page 5").
"""

import re
from typing import Optional
from collections import Counter

from loguru import logger

from app.page_index.page_store import PageStore
from app.pipelines.retrieval.hybrid_retriever import RetrievedChunk


class PageIndexRetriever:
    """
    BM25-based retrieval over full stored pages.
    No vectors involved — pure text matching.
    """

    def __init__(self):
        self.page_store = PageStore()
        self._stop_words = {
            "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for",
            "of", "with", "by", "from", "is", "was", "are", "were", "be", "been",
            "have", "has", "had", "do", "does", "did", "will", "would", "this",
            "that", "it", "not", "no", "as", "if",
        }

    async def retrieve(
        self,
        query: str,
        top_k: int = 5,
        document_id: Optional[str] = None,
        document_ids: Optional[list[str]] = None,
    ) -> list[RetrievedChunk]:
        """
        Retrieve full pages ranked by BM25 relevance.
        
        Args:
            query: Search query.
            top_k: Max pages to return.
            document_id: Single document scope (backward compat).
            document_ids: Multi-document scope (preferred).
            
        Returns:
            List of RetrievedChunk from page-level scoring.
        """
        query_tokens = self._tokenize(query)
        if not query_tokens:
            return []

        # Normalize: single → list
        if document_id and not document_ids:
            document_ids = [document_id]

        # Get all candidate pages
        if document_ids:
            doc_ids = document_ids
        else:
            doc_ids = self.page_store.list_documents()

        scored_pages: list[tuple[float, str, dict]] = []

        for doc_id in doc_ids:
            pages = self.page_store.get_pages(doc_id)
            for page in pages:
                content = page.get("content", "")
                score = self._bm25_score(query_tokens, content)
                if score > 0:
                    scored_pages.append((score, doc_id, page))

        # Sort by score descending
        scored_pages.sort(key=lambda x: x[0], reverse=True)
        top_pages = scored_pages[:top_k]

        # Convert to RetrievedChunk
        chunks = []
        for score, doc_id, page in top_pages:
            chunks.append(RetrievedChunk(
                chunk_id=f"page_{doc_id}_{page.get('page_number', 0)}",
                content=page.get("content", ""),
                score=score,
                document_id=doc_id,
                page_number=page.get("page_number"),
                chunk_index=0,
                metadata={
                    "word_count": page.get("word_count", 0),
                    "retrieval_type": "page_index",
                },
                source="page_index",
            ))

        logger.info(
            f"PageIndex retrieval: {len(chunks)} pages",
            query=query[:80],
            document_ids=document_ids,
        )

        return chunks

    def _tokenize(self, text: str) -> list[str]:
        """Tokenize text for BM25 scoring."""
        tokens = re.findall(r"[a-z0-9]+", text.lower())
        return [t for t in tokens if t not in self._stop_words and len(t) > 1]

    def _bm25_score(
        self,
        query_tokens: list[str],
        document: str,
        k1: float = 1.5,
        b: float = 0.75,
        avg_dl: float = 500.0,
    ) -> float:
        """
        Compute BM25 score for a single document against query tokens.
        Simplified single-document BM25 (no IDF across corpus).
        """
        doc_tokens = self._tokenize(document)
        if not doc_tokens:
            return 0.0

        dl = len(doc_tokens)
        tf = Counter(doc_tokens)
        score = 0.0

        for qt in query_tokens:
            if qt in tf:
                freq = tf[qt]
                numerator = freq * (k1 + 1)
                denominator = freq + k1 * (1 - b + b * (dl / avg_dl))
                score += numerator / denominator

        return score
