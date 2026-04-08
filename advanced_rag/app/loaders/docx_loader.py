"""
DOCX Loader — extracts text from Word documents using python-docx.
Preserves paragraph order and extracts table content as text.
"""

from pathlib import Path

from docx import Document as DocxDocument
from loguru import logger

from app.loaders.base_loader import BaseLoader, LoadedPage, LoaderResult
from app.core.exceptions import IngestionError
from app.utils.text_utils import clean_text


class DocxLoader(BaseLoader):
    """Extract text from DOCX files preserving paragraphs and tables."""

    supported_mime_types = [
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ]

    async def load(self, file_path: Path) -> LoaderResult:
        """Extract all text from a DOCX file."""
        try:
            doc = DocxDocument(str(file_path))
        except Exception as e:
            raise IngestionError(
                message=f"Failed to open DOCX: {file_path.name}",
                detail=str(e),
            )

        sections: list[str] = []

        # ── Extract paragraphs ────────────────────────────────────────────
        for para in doc.paragraphs:
            text = para.text.strip()
            if text:
                sections.append(text)

        # ── Extract tables ────────────────────────────────────────────────
        for table_idx, table in enumerate(doc.tables):
            table_text = self._table_to_text(table, table_idx + 1)
            if table_text.strip():
                sections.append(table_text)

        # Combine into a single page (DOCX doesn't have real "pages")
        full_text = clean_text("\n\n".join(sections))

        pages = []
        if full_text.strip():
            pages.append(LoadedPage(
                content=full_text,
                page_number=1,
                metadata={
                    "source": file_path.name,
                    "paragraph_count": len(doc.paragraphs),
                    "table_count": len(doc.tables),
                },
            ))

        # ── Document metadata ─────────────────────────────────────────────
        doc_metadata = self._extract_doc_metadata(doc)

        logger.info(
            f"DOCX loaded: {file_path.name}",
            paragraphs=len(doc.paragraphs),
            tables=len(doc.tables),
            words=pages[0].word_count if pages else 0,
        )

        return LoaderResult(
            pages=pages,
            document_metadata=doc_metadata,
        )

    def _table_to_text(self, table, table_number: int) -> str:
        """Convert a DOCX table to readable text format."""
        rows_text = []
        for row_idx, row in enumerate(table.rows):
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                if row_idx == 0:
                    rows_text.append(f"[Table {table_number}]")
                    rows_text.append(" | ".join(cells))
                    rows_text.append("-" * 40)
                else:
                    rows_text.append(" | ".join(cells))
        return "\n".join(rows_text)

    def _extract_doc_metadata(self, doc: DocxDocument) -> dict:
        """Extract DOCX core properties."""
        props = doc.core_properties
        return self._safe_metadata({
            "title": props.title,
            "author": props.author,
            "subject": props.subject,
            "category": props.category,
            "comments": props.comments,
            "last_modified_by": props.last_modified_by,
            "created": str(props.created) if props.created else None,
            "modified": str(props.modified) if props.modified else None,
        })
