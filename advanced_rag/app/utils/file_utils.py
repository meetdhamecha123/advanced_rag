"""
File and MIME-type utilities.
Safe temp file handling, MIME detection without relying on file extensions.
"""

import mimetypes
from pathlib import Path
from loguru import logger


# ── Extension→MIME overrides for container formats (ZIP-based Office files) ──
# python-magic reports these as "application/zip" because DOCX/XLSX/PPTX are
# just ZIP archives — we remap them using the file extension as the tie-breaker.
_EXT_MIME_OVERRIDES: dict[str, str] = {
    ".docx":     "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".docm":     "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx":     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xlsm":     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx":     "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".pptm":     "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    # Legacy Office formats
    ".doc":      "application/msword",
    ".xls":      "application/vnd.ms-excel",
    ".ppt":      "application/vnd.ms-powerpoint",
    # ODF formats
    ".odt":      "application/vnd.oasis.opendocument.text",
    ".ods":      "application/vnd.oasis.opendocument.spreadsheet",
    ".odp":      "application/vnd.oasis.opendocument.presentation",
    # Text / markup
    ".md":       "text/markdown",
    ".markdown": "text/markdown",
    ".txt":      "text/plain",
    ".csv":      "text/csv",
    # Images (fallback for magic-less env)
    ".jpg":      "image/jpeg",
    ".jpeg":     "image/jpeg",
    ".png":      "image/png",
    ".gif":      "image/gif",
    ".webp":     "image/webp",
    ".tiff":     "image/tiff",
    ".tif":      "image/tiff",
    ".bmp":      "image/bmp",
    # PDF
    ".pdf":      "application/pdf",
}

# MIME types that are ambiguous containers — remap via extension if possible
_CONTAINER_MIMES = {
    "application/zip",
    "application/x-zip-compressed",
    "application/octet-stream",
    "application/x-cfb",          # legacy Office compound binary (.doc, .xls)
    "application/CDFV2",          # another CFB variant
}


def detect_mime_type(file_bytes: bytes, filename: str = "") -> str:
    """
    Detect MIME type from file content (magic bytes first, extension fallback).

    Detection order:
      1. Extension override for known container/Office formats (fastest, most reliable)
      2. python-magic content-based detection (accurate for binary files)
      3. Python stdlib mimetypes (extension fallback)
      4. 'application/octet-stream' (last resort)

    Special handling:
      - DOCX/XLSX/PPTX are ZIP archives — magic returns 'application/zip'
      - Legacy .doc/.xls use CFB — magic returns 'application/x-cfb'
      Both are remapped via extension.
    """
    ext = Path(filename).suffix.lower() if filename else ""
    logger.debug(f"[MIME detect] file={filename!r}  ext={ext!r}  size={len(file_bytes)} bytes")

    # 1. Extension-based override (highest priority for container formats)
    if ext in _EXT_MIME_OVERRIDES:
        result = _EXT_MIME_OVERRIDES[ext]
        logger.debug(f"[MIME detect] ext override → {result!r}")
        return result

    # 2. python-magic content detection
    try:
        import magic  # python-magic-bin on Windows
        detected = magic.from_buffer(file_bytes[:4096], mime=True)
        logger.debug(f"[MIME detect] magic returned → {detected!r}")

        if detected and detected not in _CONTAINER_MIMES:
            return detected

        # magic returned a container — try to remap via extension
        if detected in _CONTAINER_MIMES and ext in _EXT_MIME_OVERRIDES:
            result = _EXT_MIME_OVERRIDES[ext]
            logger.debug(f"[MIME detect] container remap → {result!r}")
            return result

    except ImportError:
        logger.debug("[MIME detect] python-magic not installed — using mimetypes fallback")
    except Exception as e:
        logger.debug(f"[MIME detect] python-magic error: {e} — using mimetypes fallback")

    # 3. stdlib mimetypes fallback
    if filename:
        guessed, _ = mimetypes.guess_type(filename)
        if guessed:
            logger.debug(f"[MIME detect] mimetypes fallback → {guessed!r}")
            return guessed

    logger.warning(f"[MIME detect] could not determine MIME for {filename!r} — returning octet-stream")
    return "application/octet-stream"


def get_file_size_mb(file_bytes: bytes) -> float:
    """Return file size in megabytes."""
    return len(file_bytes) / (1024 * 1024)


def safe_filename(filename: str) -> str:
    """Sanitize filename to prevent path traversal attacks."""
    name = Path(filename).name
    safe = "".join(c for c in name if c.isalnum() or c in "._- ")
    return safe.strip() or "upload"


def get_extension(filename: str) -> str:
    """Extract and normalize file extension."""
    return Path(filename).suffix.lower()
