"""
Text processing utilities — token counting, cleaning, and normalization.
"""

import re
import unicodedata
from typing import Optional


def count_tokens(text: str, model: str = "gpt-3.5-turbo") -> int:
    """
    Count tokens in text using tiktoken.
    Falls back to word-count estimate if tiktoken unavailable.
    """
    try:
        import tiktoken
        enc = tiktoken.encoding_for_model(model)
        return len(enc.encode(text))
    except Exception:
        # Rough approximation: 1 token ≈ 4 characters
        return len(text) // 4


def clean_text(text: str) -> str:
    """
    Normalize and clean raw extracted text.
    - Normalize unicode
    - Remove control characters
    - Collapse excessive whitespace
    - Strip leading/trailing whitespace
    """
    # Unicode normalization
    text = unicodedata.normalize("NFKC", text)

    # Remove control characters (except newlines and tabs)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)

    # Collapse repeated newlines (more than 2 → 2)
    text = re.sub(r"\n{3,}", "\n\n", text)

    # Collapse repeated spaces
    text = re.sub(r" {2,}", " ", text)

    return text.strip()


def truncate_to_tokens(text: str, max_tokens: int) -> str:
    """Truncate text to fit within a token limit."""
    try:
        import tiktoken
        enc = tiktoken.encoding_for_model("gpt-3.5-turbo")
        tokens = enc.encode(text)
        if len(tokens) <= max_tokens:
            return text
        return enc.decode(tokens[:max_tokens])
    except Exception:
        # Fallback: character-based truncation
        char_limit = max_tokens * 4
        return text[:char_limit]


def split_into_sentences(text: str) -> list[str]:
    """Split text into sentences using regex (NLTK used in chunker)."""
    sentences = re.split(r"(?<=[.!?])\s+", text)
    return [s.strip() for s in sentences if s.strip()]
