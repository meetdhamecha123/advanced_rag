"""
Abstract base loader interface.
Every document loader (PDF, DOCX, Excel, TXT, Image) inherits from this.
Enforces a consistent contract: load() → list[LoadedPage].
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class LoadedPage:
    """
    Represents a single page/section/sheet extracted from a document.
    This is the universal output format for ALL loaders.
    """
    content: str                             # Extracted text content
    page_number: int = 1                     # 1-indexed page/sheet number
    metadata: dict = field(default_factory=dict)  # Loader-specific metadata

    @property
    def word_count(self) -> int:
        return len(self.content.split())

    @property
    def char_count(self) -> int:
        return len(self.content)

    def is_empty(self) -> bool:
        return len(self.content.strip()) == 0


@dataclass
class LoaderResult:
    """
    Complete output from a loader — all pages + document-level metadata.
    """
    pages: list[LoadedPage]
    total_pages: int = 0
    document_metadata: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.total_pages:
            self.total_pages = len(self.pages)

    @property
    def full_text(self) -> str:
        """Concatenate all pages into a single text."""
        return "\n\n".join(p.content for p in self.pages if not p.is_empty())

    @property
    def total_words(self) -> int:
        return sum(p.word_count for p in self.pages)

    def non_empty_pages(self) -> list[LoadedPage]:
        return [p for p in self.pages if not p.is_empty()]


class BaseLoader(ABC):
    """
    Abstract base class for all document loaders.
    
    Contract:
        - load(file_path) → LoaderResult
        - Each subclass handles exactly one document format
        - Must handle errors gracefully (never crash the pipeline)
    """

    # Override in subclasses
    supported_mime_types: list[str] = []

    @abstractmethod
    async def load(self, file_path: Path) -> LoaderResult:
        """
        Extract text and metadata from a document.
        
        Args:
            file_path: Absolute path to the uploaded file.
            
        Returns:
            LoaderResult with pages and metadata.
            
        Raises:
            IngestionError: If the file cannot be processed.
        """
        ...

    def can_handle(self, mime_type: str) -> bool:
        """Check if this loader supports the given MIME type."""
        return mime_type in self.supported_mime_types

    def _safe_metadata(self, raw: Optional[dict]) -> dict:
        """Clean metadata — ensure all values are JSON-serializable strings."""
        if not raw:
            return {}
        cleaned = {}
        for k, v in raw.items():
            if v is not None:
                cleaned[str(k)] = str(v) if not isinstance(v, (str, int, float, bool)) else v
        return cleaned
