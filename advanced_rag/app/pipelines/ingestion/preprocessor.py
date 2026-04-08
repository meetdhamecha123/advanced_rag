"""
Text preprocessor — cleans and normalizes raw text before chunking.
Removes noise, normalizes whitespace, deduplicates repeated sections.
"""

import re
import unicodedata
from typing import Optional

from loguru import logger


class Preprocessor:
    """Clean and normalize extracted text for optimal chunking."""

    # Common noise patterns to remove
    NOISE_PATTERNS = [
        r"Page \d+ of \d+",           # Page numbers
        r"\f",                          # Form feed characters
        r"^\s*\d+\s*$",               # Standalone page numbers
        r"(?:^|\n)[-_=]{3,}(?:\n|$)",  # Horizontal rules
    ]

    def preprocess(self, text: str, remove_headers_footers: bool = True) -> str:
        """
        Full preprocessing pipeline.
        
        Args:
            text: Raw extracted text from a loader.
            remove_headers_footers: Strip common header/footer patterns.
            
        Returns:
            Cleaned, normalized text ready for chunking.
        """
        if not text or not text.strip():
            return ""

        # Step 1: Unicode normalization
        text = unicodedata.normalize("NFKC", text)

        # Step 2: Remove control characters (keep newlines, tabs)
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)

        # Step 3: Remove noise patterns
        if remove_headers_footers:
            for pattern in self.NOISE_PATTERNS:
                text = re.sub(pattern, "", text, flags=re.MULTILINE)

        # Step 4: Normalize whitespace
        text = self._normalize_whitespace(text)

        # Step 5: Remove duplicate paragraphs (common in PDF headers)
        text = self._deduplicate_paragraphs(text)

        return text.strip()

    def preprocess_for_embedding(self, text: str) -> str:
        """
        Extra cleaning specifically for text that will be embedded.
        More aggressive — strips formatting artifacts.
        """
        text = self.preprocess(text)

        # Remove bullet points and list markers
        text = re.sub(r"^[\s]*[•●○■□▪▸▹►▻\-\*]\s*", "", text, flags=re.MULTILINE)

        # Remove enumeration (1. 2. a) b) etc.)
        text = re.sub(r"^[\s]*(?:\d+[.)]\s*|[a-z][.)]\s*)", "", text, flags=re.MULTILINE)

        return text.strip()

    def _normalize_whitespace(self, text: str) -> str:
        """Collapse excessive whitespace while preserving paragraph breaks."""
        # Collapse repeated spaces (not newlines)
        text = re.sub(r"[^\S\n]+", " ", text)
        # Collapse 3+ newlines into 2
        text = re.sub(r"\n{3,}", "\n\n", text)
        # Strip trailing whitespace per line
        text = "\n".join(line.rstrip() for line in text.split("\n"))
        return text

    def _deduplicate_paragraphs(self, text: str, min_length: int = 50) -> str:
        """Remove exact duplicate paragraphs (common from PDF headers/footers)."""
        paragraphs = text.split("\n\n")
        seen: set[str] = set()
        unique = []

        for para in paragraphs:
            normalized = para.strip().lower()
            if len(normalized) < min_length or normalized not in seen:
                seen.add(normalized)
                unique.append(para)

        return "\n\n".join(unique)
