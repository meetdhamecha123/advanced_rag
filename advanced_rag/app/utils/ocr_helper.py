"""
Multi-language OCR helper — auto-detects scripts and applies correct Tesseract packs.
Centralizes all OCR logic so both pdf_loader and image_loader use the same engine.
"""

import io
import subprocess
from typing import Optional
from functools import lru_cache

from loguru import logger

from app.config.settings import get_settings


@lru_cache(maxsize=1)
def get_available_tesseract_languages() -> list[str]:
    """Query Tesseract for installed language packs."""
    try:
        result = subprocess.run(
            ["tesseract", "--list-langs"],
            capture_output=True, text=True, timeout=10,
        )
        # Parse output: first line is directory, rest are language codes
        lines = result.stdout.strip().split("\n")
        langs = [line.strip() for line in lines[1:] if line.strip()]
        logger.info(f"Tesseract languages available: {len(langs)} — {', '.join(langs[:10])}...")
        return langs
    except Exception as e:
        logger.debug(f"Could not query Tesseract languages: {e}")
        return ["eng"]


def resolve_ocr_languages() -> str:
    """
    Resolve which OCR languages to use.
    
    If settings.ocr_languages == "auto":
        Use ALL installed Tesseract language packs (auto-detect).
    Otherwise:
        Use the explicit setting (e.g. "eng+hin+mar").
    """
    settings = get_settings()

    if settings.ocr_languages != "auto":
        return settings.ocr_languages

    # Auto mode: use all installed languages
    available = get_available_tesseract_languages()
    if not available:
        return "eng"

    # Combine all available languages (Tesseract handles multi-script detection)
    # But limit to avoid extreme slowness — Tesseract slows with too many packs
    # Priority: common scripts first, then alphabetical
    priority_langs = [
        "eng",        # English
        "hin",        # Hindi
        "mar",        # Marathi
        "urd",        # Urdu
        "ara",        # Arabic
        "chi_sim",    # Chinese (Simplified)
        "chi_tra",    # Chinese (Traditional)
        "jpn",        # Japanese
        "kor",        # Korean
        "rus",        # Russian
        "fra",        # French
        "deu",        # German
        "spa",        # Spanish
        "por",        # Portuguese
        "ita",        # Italian
        "nld",        # Dutch
        "tha",        # Thai
        "ben",        # Bengali
        "tam",        # Tamil
        "tel",        # Telugu
        "kan",        # Kannada
        "mal",        # Malayalam
        "guj",        # Gujarati
        "pan",        # Punjabi
        "tur",        # Turkish
        "pol",        # Polish
        "vie",        # Vietnamese
        "ukr",        # Ukrainian
        "heb",        # Hebrew
        "fas",        # Persian/Farsi
    ]

    # Filter to only installed languages, keep priority order
    selected = []
    for lang in priority_langs:
        if lang in available:
            selected.append(lang)

    # Add any remaining installed languages not in priority list
    for lang in available:
        if lang not in selected and lang != "osd":
            selected.append(lang)

    # Tesseract gets very slow beyond ~6 languages — use smart subset
    # Use OSD (script detection) + top-6 priority languages
    if len(selected) > 6:
        # Let Tesseract's LSTM engine handle it with top priorities
        final = selected[:6]
    else:
        final = selected

    lang_str = "+".join(final) if final else "eng"
    logger.info(f"OCR auto-detect: using languages: {lang_str}")
    return lang_str


def ocr_image_bytes(
    image_bytes: bytes,
    languages: Optional[str] = None,
) -> Optional[str]:
    """
    Run Tesseract OCR on raw image bytes.
    
    Args:
        image_bytes: Raw PNG/JPEG bytes.
        languages: Tesseract language string (e.g. "eng+hin"). 
                   If None, auto-resolved from settings.
    
    Returns:
        Extracted text or None if OCR fails.
    """
    if languages is None:
        languages = resolve_ocr_languages()

    try:
        from PIL import Image
        import pytesseract

        img = Image.open(io.BytesIO(image_bytes))

        # Convert to RGB if necessary (Tesseract needs RGB or grayscale)
        if img.mode not in ("L", "RGB"):
            img = img.convert("RGB")

        text = pytesseract.image_to_string(
            img,
            lang=languages,
            config="--oem 1",  # LSTM engine (better for multilingual)
        )
        return text.strip() if text else None

    except ImportError:
        logger.debug("pytesseract not installed — OCR not available")
        return None
    except Exception as e:
        logger.debug(f"Tesseract OCR failed: {e}")
        return None


def ocr_pil_image(
    img,
    languages: Optional[str] = None,
) -> Optional[str]:
    """
    Run Tesseract OCR on a PIL Image object directly.
    
    Args:
        img: PIL Image object.
        languages: Tesseract language string. Auto-resolved if None.
    
    Returns:
        Extracted text or None.
    """
    if languages is None:
        languages = resolve_ocr_languages()

    try:
        import pytesseract

        if img.mode not in ("L", "RGB"):
            img = img.convert("RGB")

        text = pytesseract.image_to_string(
            img,
            lang=languages,
            config="--oem 1",
        )
        return text.strip() if text else None

    except ImportError:
        return None
    except Exception as e:
        logger.debug(f"OCR failed: {e}")
        return None
