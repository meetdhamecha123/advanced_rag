"""
Structured logging setup using Loguru.
Text mode: clean, colorful, readable terminal output.
JSON mode: machine-parseable for production log aggregators.
"""

import sys
from loguru import logger

from app.config.settings import get_settings


def setup_logging() -> None:
    """Configure Loguru for clean, readable logs."""
    settings = get_settings()

    # Remove all default handlers
    logger.remove()

    if settings.log_format == "json":
        # ── JSON mode: for production (ELK, Datadog, etc.) ────────────────
        logger.add(
            sys.stderr,
            level=settings.log_level,
            format="{message}",
            serialize=True,
            backtrace=True,
            diagnose=settings.debug,
        )
    else:
        # ── Text mode: clean and readable for development ─────────────────
        logger.add(
            sys.stderr,
            level=settings.log_level,
            format=(
                "<green>{time:HH:mm:ss}</green> | "
                "<level>{level: <8}</level> | "
                "<level>{message}</level>"
            ),
            colorize=True,
            backtrace=True,
            diagnose=settings.debug,
        )

    # Set default extra fields
    logger.configure(extra={"request_id": "-"})

    logger.info(f"🚀 Logging ready ({settings.log_format} mode, {settings.log_level})")
