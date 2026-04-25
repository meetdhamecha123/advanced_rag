"""
Sparse vector encoder using BM25 (rank_bm25).
Produces sparse representations for hybrid search in Qdrant.
"""

import re
import hashlib
from typing import Optional
from collections import Counter

from loguru import logger


class SparseEncoder:
    """
    BM25-based sparse vector encoder for hybrid search.
    Converts text into sparse vectors (term → weight) for Qdrant sparse index.

    Uses hashlib for deterministic token hashing — safe across server restarts.
    (Python's built-in hash() is randomized via PYTHONHASHSEED.)
    """

    def __init__(self):
        self._tokenizer_ready = False

    def _ensure_tokenizer(self) -> None:
        """Lazy init for tokenizer resources."""
        if self._tokenizer_ready:
            return
        # Basic tokenizer — no heavy NLTK/spaCy dependency for sparse encoding
        self._stop_words = {
            "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for",
            "of", "with", "by", "from", "is", "was", "are", "were", "be", "been",
            "being", "have", "has", "had", "do", "does", "did", "will", "would",
            "could", "should", "may", "might", "can", "shall", "this", "that",
            "these", "those", "it", "its", "not", "no", "as", "if", "then",
        }
        self._tokenizer_ready = True

    def tokenize(self, text: str) -> list[str]:
        """Tokenize and clean text for sparse encoding."""
        self._ensure_tokenizer()
        # Lowercase + split on non-alphanumeric
        tokens = re.findall(r"[a-z0-9]+", text.lower())
        # Remove stop words and short tokens
        return [t for t in tokens if t not in self._stop_words and len(t) > 1]

    def encode(self, text: str) -> dict[int, float]:
        """
        Encode text into a sparse vector.
        Returns {token_hash: weight} mapping for Qdrant sparse index.
        
        Uses simple TF-based weighting (term frequency normalized).
        """
        tokens = self.tokenize(text)
        if not tokens:
            return {}

        # Term frequency
        tf = Counter(tokens)
        max_freq = max(tf.values())

        # Normalized TF as sparse vector
        # Key = hash of token (consistent mapping), Value = normalized TF
        sparse: dict[int, float] = {}
        for token, freq in tf.items():
            # Deterministic hash using SHA-256 — safe across restarts
            # (Python's hash() is randomized via PYTHONHASHSEED)
            token_hash = int(hashlib.sha256(token.encode()).hexdigest(), 16) % (2**31)
            weight = 0.5 + 0.5 * (freq / max_freq)    # Augmented TF
            sparse[token_hash] = weight

        return sparse

    def encode_batch(self, texts: list[str]) -> list[dict[int, float]]:
        """Encode multiple texts into sparse vectors."""
        return [self.encode(text) for text in texts]

    def encode_for_qdrant(self, text: str) -> tuple[list[int], list[float]]:
        """
        Encode text into Qdrant-compatible sparse vector format.
        Returns (indices, values) tuple.
        """
        sparse = self.encode(text)
        if not sparse:
            return [], []
        indices = sorted(sparse.keys())
        values = [sparse[i] for i in indices]
        return indices, values
