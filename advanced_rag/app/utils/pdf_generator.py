"""Common PDF Generation Service for Reports (Gmail / Slack / Drive / API exports).

Provides a single unified interface (`md_to_pdf`) for converting Markdown text,
tables, headers, bullet lists, and embedded charts into a polished PDF document bytes.
"""
from __future__ import annotations

from app.integrations.providers.slack.pdf_report import md_to_pdf

__all__ = ["md_to_pdf"]
