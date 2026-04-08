"""
File validation utilities — enforces size and MIME type rules before processing.
"""

from app.core.exceptions import FileTooLargeError, UnsupportedFileTypeError
from app.utils.file_utils import detect_mime_type, get_file_size_mb


def validate_file(
    file_bytes: bytes,
    filename: str,
    max_size_bytes: int,
    allowed_mimes: list[str],
) -> str:
    """
    Validate uploaded file size and MIME type.
    Returns detected MIME type on success, raises on failure.
    """
    # Size check
    if len(file_bytes) > max_size_bytes:
        raise FileTooLargeError(
            size_mb=get_file_size_mb(file_bytes),
            max_mb=max_size_bytes // (1024 * 1024),
        )

    # MIME type check (content-based, not extension)
    mime_type = detect_mime_type(file_bytes, filename)
    if mime_type not in allowed_mimes:
        raise UnsupportedFileTypeError(mime_type)

    return mime_type
