"""
Page Index Retriever — vectorless full-page retrieval using BM25 scoring.
Completely Qdrant-independent. Handles queries needing long context
that chunking would destroy (e.g., "summarize page 5").

Now uses proper BM25 with IDF (Inverse Document Frequency) across the
full page corpus — not just term frequency like before.
"""

import math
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

    Uses full BM25 formula: TF × IDF
    - TF: saturating term frequency per document
    - IDF: inverse document frequency across the corpus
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

        # An EXPLICIT empty selection means no documents are selected — return
        # nothing rather than falling through to list_documents(), which would
        # score EVERY indexed document's pages.
        if document_ids is not None and len(document_ids) == 0 and not document_id:
            return []

        # Normalize: single → list
        if document_id and not document_ids:
            document_ids = [document_id]

        # Get all candidate pages
        if document_ids:
            doc_ids = document_ids
        else:
            doc_ids = self.page_store.list_documents()

        # ── Collect all pages and pre-tokenize for IDF computation ────────
        all_pages: list[tuple[str, dict, list[str]]] = []  # (doc_id, page, tokens)
        doc_lengths: list[int] = []

        for doc_id in doc_ids:
            pages = await self.page_store.get_pages_async(doc_id)
            for page in pages:
                content = page.get("content", "")
                tokens = self._tokenize(content)
                if tokens:
                    all_pages.append((doc_id, page, tokens))
                    doc_lengths.append(len(tokens))

        if not all_pages:
            return []

        # ── Compute corpus-level statistics ───────────────────────────────
        n_docs = len(all_pages)
        avg_dl = sum(doc_lengths) / n_docs if n_docs else 1.0

        # Document frequency: how many pages contain each query token
        doc_freq: dict[str, int] = Counter()
        for _, _, tokens in all_pages:
            unique_tokens = set(tokens)
            for qt in query_tokens:
                if qt in unique_tokens:
                    doc_freq[qt] += 1

        # IDF for each query token (BM25 variant with +0.5 smoothing)
        idf: dict[str, float] = {}
        for qt in query_tokens:
            df = doc_freq.get(qt, 0)
            # BM25 IDF formula: log((N - df + 0.5) / (df + 0.5) + 1)
            idf[qt] = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)

        # ── Score each page using full BM25 ───────────────────────────────
        scored_pages: list[tuple[float, str, dict]] = []
        k1 = 1.5
        b = 0.75

        for doc_id, page, tokens in all_pages:
            dl = len(tokens)
            tf = Counter(tokens)
            score = 0.0

            for qt in query_tokens:
                if qt in tf:
                    freq = tf[qt]
                    # BM25 TF saturation
                    tf_score = (freq * (k1 + 1)) / (freq + k1 * (1 - b + b * (dl / avg_dl)))
                    # Multiply by IDF
                    score += idf.get(qt, 0.0) * tf_score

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
            f"PageIndex retrieval: {len(chunks)} pages (corpus={n_docs}, avg_dl={avg_dl:.0f})",
            query=query[:80],
            document_ids=document_ids,
        )

        return chunks

    def _tokenize(self, text: str) -> list[str]:
        """Tokenize text for BM25 scoring."""
        tokens = re.findall(r"[a-z0-9]+", text.lower())
        return [t for t in tokens if t not in self._stop_words and len(t) > 1]
