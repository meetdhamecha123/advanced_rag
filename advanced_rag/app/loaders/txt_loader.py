"""
Text Loader — handles plain text (.txt) and Markdown (.md) files.
Simple but necessary — handles encoding detection and normalization.
"""

from pathlib import Path

from loguru import logger

from app.loaders.base_loader import BaseLoader, LoadedPage, LoaderResult
from app.core.exceptions import IngestionError
from app.utils.text_utils import clean_text


class TxtLoader(BaseLoader):
    """Load plain text and Markdown files."""

    supported_mime_types = [
        "text/plain",
        "text/markdown",
    ]

    # Common encodings to try in order
    ENCODINGS = ["utf-8", "utf-8-sig", "latin-1", "cp1252", "ascii"]

    async def load(self, file_path: Path) -> LoaderResult:
        """Read text file with encoding auto-detection."""
        text = None

        for encoding in self.ENCODINGS:
            try:
                text = file_path.read_text(encoding=encoding)
                break
            except (UnicodeDecodeError, ValueError):
                continue

        if text is None:
            # Last resort: ignore errors
            try:
                text = file_path.read_text(encoding="utf-8", errors="replace")
            except Exception as e:
                raise IngestionError(
                    message=f"Failed to read text file: {file_path.name}",
                    detail=str(e),
                )

        cleaned = clean_text(text)

        pages = []
        if cleaned.strip():
            pages.append(LoadedPage(
                content=cleaned,
                page_number=1,
                metadata={
                    "source": file_path.name,
                    "file_type": file_path.suffix.lower(),
                    "char_count": len(cleaned),
                    "line_count": cleaned.count("\n") + 1,
                },
            ))

        logger.info(
            f"Text file loaded: {file_path.name}",
            chars=len(cleaned),
            words=len(cleaned.split()),
        )

        return LoaderResult(
            pages=pages,
            document_metadata={
                "file_type": file_path.suffix.lower(),
                "encoding": "utf-8",
            },
        )
