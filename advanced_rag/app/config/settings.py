"""
Centralized application settings via Pydantic BaseSettings.
All configuration is loaded from environment variables / .env file.
No magic numbers — every threshold lives here or in constants.py.
"""

from pathlib import Path
from functools import lru_cache
from typing import Optional

from pydantic_settings import BaseSettings
from pydantic import Field, field_validator


# ─── Derived paths ───────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parents[2]  # → advanced_rag/
STORAGE_DIR = PROJECT_ROOT / "storage"


class Settings(BaseSettings):
    """Application settings loaded from .env with validation."""

    # ── Application ──────────────────────────────────────────────────────
    app_name: str = "Advanced RAG System"
    app_version: str = "1.0.0"
    debug: bool = False
    environment: str = Field(default="development", pattern=r"^(development|staging|production)$")
    host: str = "0.0.0.0"
    port: int = 8000

    # ── API ──────────────────────────────────────────────────────────────
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = ["*"]

    # ── Authentication ───────────────────────────────────────────────────
    # Set RAG_API_KEY to enable API key authentication on all endpoints.
    # Leave empty to disable auth (development mode).
    rag_api_key: str = Field(default="", description="API key for endpoint auth (empty = disabled)")
    # Paths that never require authentication (even when rag_api_key is set)
    auth_excluded_paths: list[str] = ["/api/v1/health", "/api/v1/health/ready", "/docs", "/redoc", "/openapi.json"]

    # ── LLM (OpenAI SDK → Gemini base URL) ────────────────────────────────
    gemini_api_key: str = Field(default="", description="Gemini API key")
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    gemini_model: str = "gemini-2.5-flash"
    gemini_temperature: float = 0.3
    gemini_max_tokens: int = 4096
    gemini_timeout: int = 60
    gemini_max_retries: int = 3

    # Qdrant connection — local file (dev) or remote server (Docker/prod)
    qdrant_host: Optional[str] = None        # Set to 'qdrant' in Docker
    qdrant_port: int = 6333
    qdrant_use_grpc: bool = False
    qdrant_path: str = str(STORAGE_DIR / "qdrant_data")   # Used only when qdrant_host is None
    qdrant_collection_name: str = "documents"
    qdrant_dense_vector_size: int = 384  # all-MiniLM-L6-v2
    qdrant_on_disk: bool = True

    # ── Embeddings (multilingual) ────────────────────────────────────────
    embedding_model: str = "all-MiniLM-L6-v2"
    embedding_batch_size: int = 64
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    reranker_top_k: int = 10

    # ── OCR / Multi-language ─────────────────────────────────────────────
    # Set to "auto" for automatic script detection, or specify Tesseract packs
    # e.g. "eng+hin+mar" or "eng+chi_sim+jpn+kor+ara+rus+fra+deu+spa"
    ocr_languages: str = "auto"
    # Used only when ocr_languages="auto" — installs all available packs
    ocr_auto_detect: bool = True

    # ── Chunking ─────────────────────────────────────────────────────────
    chunk_size: int = 512
    chunk_overlap: int = 50
    max_chunks_per_document: int = 5000

    # ── Retrieval ────────────────────────────────────────────────────────
    retrieval_top_k: int = 20
    hybrid_dense_weight: float = 0.7  # dense vs sparse fusion weight
    hybrid_sparse_weight: float = 0.3
    page_index_top_k: int = 5

    # ── CAG Semantic Cache ───────────────────────────────────────────────
    cache_enabled: bool = True
    cache_dir: str = str(STORAGE_DIR / "cache")
    cache_similarity_threshold: float = 0.92
    cache_ttl_seconds: int = 86400  # 24 hours
    cache_max_size: int = 10000

    # ── PageIndex ────────────────────────────────────────────────────────
    page_index_dir: str = str(STORAGE_DIR / "page_index")

    # ── File Upload ──────────────────────────────────────────────────────
    upload_dir: str = str(STORAGE_DIR / "uploads")
    max_upload_size_mb: int = 100
    allowed_mime_types: list[str] = [
        # ── PDF ──────────────────────────────────────────────────────────────
        "application/pdf",
        # ── Microsoft Office (modern Open XML) ───────────────────────────────
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",   # .docx
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",         # .xlsx
        "application/vnd.openxmlformats-officedocument.presentationml.presentation", # .pptx
        # ── Microsoft Office (legacy binary) ─────────────────────────────────
        "application/msword",                        # .doc
        "application/vnd.ms-excel",                  # .xls
        "application/vnd.ms-powerpoint",             # .ppt
        # ── ODF / LibreOffice ─────────────────────────────────────────────────
        "application/vnd.oasis.opendocument.text",           # .odt
        "application/vnd.oasis.opendocument.spreadsheet",    # .ods
        "application/vnd.oasis.opendocument.presentation",   # .odp
        # ── Plain text / markup ──────────────────────────────────────────────
        "text/plain",        # .txt
        "text/csv",          # .csv
        "text/markdown",     # .md
        "text/html",         # .html (treated as text)
        # ── Images ───────────────────────────────────────────────────────────
        "image/png",
        "image/jpeg",        # .jpg / .jpeg
        "image/tiff",
        "image/webp",
        "image/gif",
        "image/bmp",
    ]

    # ── Database (SQLite metadata) ───────────────────────────────────────
    database_url: str = f"sqlite+aiosqlite:///{STORAGE_DIR / 'metadata.db'}"

    # ── Logging ──────────────────────────────────────────────────────────
    log_level: str = "INFO"
    log_format: str = "text"  # "text" (dev) or "json" (production)
    log_file: Optional[str] = None

    # ── DuckDB (CSV/Excel analytics) ────────────────────────────────────
    duckdb_path: str = str(STORAGE_DIR / "analytics.duckdb")

    @field_validator("gemini_api_key")
    @classmethod
    def validate_api_key(cls, v: str) -> str:
        if not v:
            import warnings
            warnings.warn(
                "GEMINI_API_KEY is not set. LLM features will be unavailable.",
                UserWarning,
                stacklevel=2,
            )
        return v

    model_config = {
        "env_file": str(PROJECT_ROOT / ".env"),
        "env_file_encoding": "utf-8",
        "case_sensitive": False,
        "extra": "ignore",
    }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings singleton. Reset with get_settings.cache_clear()."""
    return Settings()
