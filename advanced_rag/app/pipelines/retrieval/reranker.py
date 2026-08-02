"""
Cross-Encoder Reranker — reranks retrieved chunks using a cross-encoder model.
More accurate than bi-encoder similarity but slower — applied AFTER initial retrieval.
Uses sentence-transformers CrossEncoder.
"""

import math
from typing import Optional
from loguru import logger

from app.pipelines.retrieval.hybrid_retriever import RetrievedChunk
from app.config.settings import get_settings


class Reranker:
    """
    Reranks retrieved chunks using a cross-encoder model.
    Cross-encoders score (query, passage) pairs jointly — more accurate
    than the bi-encoder used for initial retrieval.
    """

    _model = None

    def __init__(self):
        self.settings = get_settings()
        self.model_name = self.settings.reranker_model
        self.top_k = self.settings.reranker_top_k

    def _load_model(self) -> None:
        """Lazy-load the cross-encoder model on first use."""
        if Reranker._model is not None:
            return

        try:
            from sentence_transformers import CrossEncoder
            logger.info(f"Loading reranker model: {self.model_name}")
            Reranker._model = CrossEncoder(self.model_name)
            logger.info(f"Reranker model loaded: {self.model_name}")
        except ImportError:
            logger.warning(
                "sentence-transformers not installed — reranking disabled. "
                "Install with: pip install sentence-transformers"
            )
        except Exception as e:
            logger.error(f"Failed to load reranker: {e}")

    async def rerank(
        self,
        query: str,
        chunks: list[RetrievedChunk],
        top_k: Optional[int] = None,
    ) -> list[RetrievedChunk]:
        """
        Rerank chunks using the cross-encoder.
        
        Args:
            query: Original user query.
            chunks: Retrieved chunks to rerank.
            top_k: Max chunks to keep after reranking.
            
        Returns:
            Reranked and filtered list of chunks.
        """
        if not chunks:
            return []

        top_k = top_k or self.top_k

        # Try to use the cross-encoder model
        self._load_model()

        if Reranker._model is None:
            # Fallback: return top_k by original score
            logger.debug("Reranker unavailable — returning original ranking")
            return chunks[:top_k]

        # Cross-encoder scoring
        pairs = [(query, chunk.content) for chunk in chunks]

        try:
            scores = Reranker._model.predict(pairs)

            # Update chunk scores and sort.
            #
            # ms-marco cross-encoders emit RAW LOGITS — unbounded, and routinely
            # negative for perfectly relevant passages. Downstream, filter_by_threshold
            # compares chunk.score against thresholds calibrated for 0–1 similarity
            # (0.1–0.25). Writing the logit straight into chunk.score therefore
            # silently discarded almost every real content chunk: on a RAG-types
            # document the rows scored -3.2 to -6.3 and only the title survived, so
            # retrieval reported "0 chunks" while holding 14. Squashing through a
            # sigmoid puts the score back on the scale the thresholds assume while
            # preserving the ranking exactly (sigmoid is monotonic).
            for chunk, score in zip(chunks, scores):
                chunk.score = 1.0 / (1.0 + math.exp(-float(score)))
                chunk.metadata["rerank_logit"] = float(score)
                chunk.metadata["reranked"] = True

            chunks.sort(key=lambda c: c.score, reverse=True)

            logger.info(
                f"Reranked {len(chunks)} chunks → top {top_k}",
                top_score=f"{chunks[0].score:.4f}" if chunks else "N/A",
            )

        except Exception as e:
            logger.warning(f"Reranking failed, keeping original order: {e}")

        return chunks[:top_k]
