"""
PDF Loader — extracts text page-by-page using PyMuPDF (fitz).
If a page has no extractable text but has images → auto-triggers OCR.
Handles: regular PDFs, scanned PDFs, PPT-to-PDF, image-heavy docs.
Multi-language OCR auto-detection (100+ languages via Tesseract LSTM).
"""

from pathlib import Path
from typing import Optional

import fitz  # PyMuPDF
from loguru import logger

from app.loaders.base_loader import BaseLoader, LoadedPage, LoaderResult
from app.core.exceptions import IngestionError
from app.utils.text_utils import clean_text
from app.utils.ocr_helper import ocr_image_bytes, resolve_ocr_languages


class PDFLoader(BaseLoader):
    """
    Extract text from PDF files using PyMuPDF.
    Auto-detects image-only pages (scanned PDFs, PPT exports) and
    runs multi-language OCR on them via Tesseract LSTM engine.
    """

    supported_mime_types = ["application/pdf"]

    # Minimum text length to consider a page "text-based"
    MIN_TEXT_THRESHOLD = 30

    async def load(self, file_path: Path) -> LoaderResult:
        """Extract text from each PDF page, with OCR fallback for image pages."""
        try:
            doc = fitz.open(str(file_path))
        except Exception as e:
            raise IngestionError(
                message=f"Failed to open PDF: {file_path.name}",
                detail=str(e),
            )

        pages: list[LoadedPage] = []
        doc_metadata = self._extract_doc_metadata(doc)
        ocr_pages_count = 0
        ocr_languages = resolve_ocr_languages()

        for page_num in range(len(doc)):
            try:
                page = doc[page_num]

                # Step 1: Try normal text extraction
                text = page.get_text("text")
                cleaned = clean_text(text)

                # Step 2: If no text → page is likely an image (scanned/PPT)
                if len(cleaned.strip()) < self.MIN_TEXT_THRESHOLD:
                    logger.debug(
                        f"Page {page_num + 1} has minimal text ({len(cleaned.strip())} chars). "
                        f"Attempting OCR (langs={ocr_languages})..."
                    )
                    ocr_text = self._ocr_page(page, page_num + 1, ocr_languages)
                    if ocr_text and len(ocr_text.strip()) > len(cleaned.strip()):
                        cleaned = clean_text(ocr_text)
                        ocr_pages_count += 1

                if cleaned.strip():
                    pages.append(LoadedPage(
                        content=cleaned,
                        page_number=page_num + 1,
                        metadata={
                            "source": file_path.name,
                            "page": page_num + 1,
                            "total_pages": len(doc),
                            "width": page.rect.width,
                            "height": page.rect.height,
                            "ocr_applied": len(text.strip()) < self.MIN_TEXT_THRESHOLD,
                        },
                    ))
            except Exception as e:
                logger.warning(
                    f"Failed to extract page {page_num + 1} from {file_path.name}: {e}"
                )
                continue

        # Save before closing — can't access doc after close
        total_page_count = len(doc)
        doc.close()

        if not pages:
            logger.warning(f"No text extracted from PDF: {file_path.name}")

        total_words = sum(p.word_count for p in pages)
        logger.info(
            f"📄 PDF: {file_path.name} → {len(pages)}/{total_page_count} pages, "
            f"{total_words} words (OCR: {ocr_pages_count} pages)"
        )

        return LoaderResult(
            pages=pages,
            total_pages=total_page_count,
            document_metadata={
                **doc_metadata,
                "ocr_pages_count": ocr_pages_count,
                "ocr_languages": ocr_languages,
            },
        )

    def _ocr_page(
        self,
        page: fitz.Page,
        page_number: int,
        ocr_languages: str,
    ) -> Optional[str]:
        """
        OCR a PDF page by extracting images and running Tesseract.
        Falls back to rendering the full page as an image if no embedded images.
        """
        ocr_text = ""

        # Strategy 1: Extract embedded images from the page
        image_list = page.get_images(full=True)

        if image_list:
            for img_info in image_list:
                try:
                    xref = img_info[0]
                    base_image = page.parent.extract_image(xref)
                    image_bytes = base_image["image"]
                    text = ocr_image_bytes(image_bytes, ocr_languages)
                    if text:
                        ocr_text += text + "\n"
                except Exception as e:
                    logger.debug(f"Image extraction failed for xref {img_info[0]}: {e}")
                    continue

        # Strategy 2: Render full page as image and OCR it
        if not ocr_text.strip():
            try:
                mat = fitz.Matrix(300 / 72, 300 / 72)  # 300 DPI
                pix = page.get_pixmap(matrix=mat)
                image_bytes = pix.tobytes("png")
                ocr_text = ocr_image_bytes(image_bytes, ocr_languages) or ""

                if ocr_text:
                    logger.debug(f"Page {page_number} OCR via render: {len(ocr_text)} chars")
            except Exception as e:
                logger.debug(f"Page render OCR failed for page {page_number}: {e}")

        return ocr_text.strip() if ocr_text.strip() else None

    def _extract_doc_metadata(self, doc: fitz.Document) -> dict:
        """Extract PDF-level metadata (title, author, creator, etc.)."""
        meta = doc.metadata or {}
        return self._safe_metadata({
            "title": meta.get("title"),
            "author": meta.get("author"),
            "subject": meta.get("subject"),
            "creator": meta.get("creator"),
            "producer": meta.get("producer"),
            "creation_date": meta.get("creationDate"),
            "modification_date": meta.get("modDate"),
            "pdf_version": doc.version if hasattr(doc, "version") else None,
            "is_encrypted": doc.is_encrypted,
            "page_count": len(doc),
        })
