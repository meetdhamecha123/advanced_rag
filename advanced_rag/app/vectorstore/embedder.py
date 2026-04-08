"""
Dense embedding wrapper using sentence-transformers.
Supports all HuggingFace models including BAAI/bge-m3 (multilingual, 1024-dim).
"""

from typing import Optional
import numpy as np
from loguru import logger

from app.config.settings import get_settings


class Embedder:
    """
    Dense vector embeddings via sentence-transformers.
    Singleton — model loaded once, reused across all requests.
    """

    _instance: Optional["Embedder"] = None
    _model = None

    def __new__(cls) -> "Embedder":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if self._model is not None:
            return
        settings = get_settings()
        self.model_name = settings.embedding_model
        self.batch_size = settings.embedding_batch_size
        self._load_model()

    def _load_model(self) -> None:
        """Load embedding model via sentence-transformers."""
        try:
            from sentence_transformers import SentenceTransformer
            logger.info(f"📦 Loading embedding model: {self.model_name}")
            self._model = SentenceTransformer(self.model_name)
            logger.info(f"✅ Embedding model loaded: {self.model_name}")
        except Exception as e:
            logger.error(f"❌ Failed to load embedding model: {e}")
            raise

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Generate dense embeddings for a list of texts."""
        if not texts:
            return []

        embeddings = self._model.encode(
            texts,
            batch_size=self.batch_size,
            show_progress_bar=False,
            normalize_embeddings=True,
        )
        vectors = embeddings.tolist()

        logger.debug(f"Embedded {len(texts)} texts → {len(vectors)} vectors (dim={len(vectors[0])})")
        return vectors

    def embed_query(self, query: str) -> list[float]:
        """Generate a dense embedding for a single query string."""
        results = self.embed_texts([query])
        return results[0] if results else []

    @property
    def dimension(self) -> int:
        """Return the embedding vector dimension."""
        test = self.embed_texts(["test"])
        return len(test[0]) if test else 1024
