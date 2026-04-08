"""
Image Loader — extracts text from images using multi-language OCR.
Auto-detects installed Tesseract language packs — works with ANY language.
Supports PNG, JPEG, TIFF.
"""

from pathlib import Path

from loguru import logger

from app.loaders.base_loader import BaseLoader, LoadedPage, LoaderResult
from app.core.exceptions import IngestionError
from app.utils.text_utils import clean_text
from app.utils.ocr_helper import ocr_pil_image, resolve_ocr_languages


class ImageLoader(BaseLoader):
    """Extract text from images via auto-detect multi-language OCR."""

    supported_mime_types = [
        "image/png",
        "image/jpeg",
        "image/tiff",
    ]

    async def load(self, file_path: Path) -> LoaderResult:
        """Run OCR on an image file to extract text."""
        try:
            from PIL import Image
            img = Image.open(str(file_path))
        except Exception as e:
            raise IngestionError(
                message=f"Failed to open image: {file_path.name}",
                detail=str(e),
            )

        ocr_languages = resolve_ocr_languages()

        # ── Multi-language OCR (auto-detect) ──────────────────────────────
        text = ocr_pil_image(img, ocr_languages)
        ocr_engine = "tesseract" if text else "none"

        # ── Fallback: no text extracted ───────────────────────────────────
        if not text or not text.strip():
            logger.warning(
                f"No text extracted from image: {file_path.name}. "
                "Install Tesseract + language packs for OCR support."
            )
            text = (
                f"[Image file: {file_path.name} — no text extracted "
                f"(OCR not available or image has no text)]"
            )
            ocr_engine = "none"

        cleaned = clean_text(text)

        pages = [LoadedPage(
            content=cleaned,
            page_number=1,
            metadata={
                "source": file_path.name,
                "ocr_engine": ocr_engine,
                "ocr_languages": ocr_languages,
                "image_width": img.width,
                "image_height": img.height,
                "image_mode": img.mode,
                "image_format": img.format,
            },
        )]

        img.close()

        logger.info(
            f"Image loaded: {file_path.name}",
            ocr_engine=ocr_engine,
            ocr_languages=ocr_languages,
            chars=len(cleaned),
        )

        return LoaderResult(
            pages=pages,
            document_metadata={
                "ocr_engine": ocr_engine,
                "ocr_languages": ocr_languages,
                "image_dimensions": f"{img.width}x{img.height}",
            },
        )
