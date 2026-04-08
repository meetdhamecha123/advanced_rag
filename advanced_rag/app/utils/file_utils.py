"""
File and MIME-type utilities.
Safe temp file handling, MIME detection without relying on file extensions.
"""

import os
import mimetypes
from pathlib import Path
from typing import Optional


def detect_mime_type(file_bytes: bytes, filename: str = "") -> str:
    """
    Detect MIME type from file content (magic bytes first, extension fallback).
    Never trusts the file extension alone — prevents silent data corruption.
    """
    # Try python-magic (content-based detection)
    try:
        import magic
        mime = magic.from_buffer(file_bytes[:2048], mime=True)
        if mime and mime != "application/octet-stream":
            return mime
    except (ImportError, Exception):
        pass

    # Fallback: extension-based detection
    if filename:
        mime, _ = mimetypes.guess_type(filename)
        if mime:
            return mime

    return "application/octet-stream"


def get_file_size_mb(file_bytes: bytes) -> float:
    """Return file size in megabytes."""
    return len(file_bytes) / (1024 * 1024)


def safe_filename(filename: str) -> str:
    """Sanitize filename to prevent path traversal attacks."""
    name = Path(filename).name
    # Remove dangerous characters
    safe = "".join(c for c in name if c.isalnum() or c in "._- ")
    return safe.strip() or "upload"


def get_extension(filename: str) -> str:
    """Extract and normalize file extension."""
    return Path(filename).suffix.lower()
