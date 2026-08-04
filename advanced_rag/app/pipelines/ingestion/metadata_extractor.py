"""
Metadata extractor — enriches chunks with document-level metadata.
Extracts title, author, language, and attaches to every chunk for filtering.
"""

from typing import Optional
from app.loaders.base_loader import LoaderResult


class MetadataExtractor:
    """Extract and enrich document-level metadata from loader results."""

    def extract(
        self,
        loader_result: LoaderResult,
        document_id: str,
        filename: str,
        mime_type: str,
    ) -> dict:
        """
        Build a comprehensive metadata dict from the loader result.
        This metadata is attached to every chunk for retrieval-time filtering.
        
        Returns:
            dict with keys: document_id, title, author, source, mime_type,
                           page_count, document_word_count, language

        Note the DOCUMENT's total word count is exposed as ``document_word_count``, not
        ``word_count``. The chunk payload has its own per-chunk ``word_count``, and the
        two collided when this dict was merged into it — the document total silently won,
        so every chunk reported the whole document's length.
        """
        doc_meta = loader_result.document_metadata

        return {
            "document_id": document_id,
            "title": doc_meta.get("title") or _title_from_filename(filename),
            "author": doc_meta.get("author"),
            "source": filename,
            "mime_type": mime_type,
            "page_count": loader_result.total_pages,
            "document_word_count": loader_result.total_words,
            "language": doc_meta.get("language") or self._detect_language(loader_result),
        }

    def _detect_language(self, loader_result: LoaderResult) -> str:
        """Simple heuristic language detection from content."""
        text = loader_result.full_text[:1000]
        if not text:
            return "en"

        # Very basic heuristic — count common English words
        english_words = {"the", "and", "is", "in", "to", "of", "a", "for", "that", "with"}
        words = set(text.lower().split())
        overlap = len(words & english_words)

        return "en" if overlap >= 3 else "unknown"


def _title_from_filename(filename: str) -> str:
    """Derive a title from the filename."""
    from pathlib import Path
    stem = Path(filename).stem
    # Replace underscores/hyphens with spaces and title-case
    return stem.replace("_", " ").replace("-", " ").title()
