"""
Application-wide constants. No magic numbers in business logic.
All thresholds, limits, and labels centralized here.
"""

# ─── Document Types ──────────────────────────────────────────────────────────
SUPPORTED_EXTENSIONS = {
    ".pdf", ".docx", ".doc", ".xlsx", ".xls", ".csv",
    ".txt", ".md", ".png", ".jpg", ".jpeg", ".tiff", ".tif",
}

MIME_TO_LOADER = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "excel",
    "application/vnd.ms-excel": "excel",
    "text/plain": "txt",
    "text/csv": "csv",
    "text/markdown": "txt",
    "image/png": "image",
    "image/jpeg": "image",
    "image/tiff": "image",
}

# ─── Chunking ────────────────────────────────────────────────────────────────
DEFAULT_CHUNK_SIZE = 512
DEFAULT_CHUNK_OVERLAP = 50
MIN_CHUNK_SIZE = 100
MAX_CHUNK_SIZE = 2048

# ─── Embedding ───────────────────────────────────────────────────────────────
EMBEDDING_DIMENSION = 384          # all-MiniLM-L6-v2 (matches settings.qdrant_dense_vector_size)
MAX_EMBEDDING_BATCH = 128

# ─── Retrieval ───────────────────────────────────────────────────────────────
DEFAULT_RETRIEVAL_TOP_K = 20
DEFAULT_RERANKER_TOP_K = 10
MIN_SIMILARITY_SCORE = 0.3
HYBRID_RRF_K = 60                 # Reciprocal Rank Fusion constant

# ─── Cache ───────────────────────────────────────────────────────────────────
CACHE_KEY_PREFIX = "rag_cache"
CACHE_DEFAULT_TTL = 86400          # 24 hours in seconds
CACHE_SIMILARITY_THRESHOLD = 0.92

# ─── LLM ─────────────────────────────────────────────────────────────────────
MAX_CONTEXT_TOKENS = 30000
MAX_RESPONSE_TOKENS = 4096
DEFAULT_TEMPERATURE = 0.3

# ─── API ─────────────────────────────────────────────────────────────────────
MAX_UPLOAD_SIZE_BYTES = 100 * 1024 * 1024  # 100 MB
REQUEST_TIMEOUT_SECONDS = 300

# ─── Status Labels ───────────────────────────────────────────────────────────
class DocumentStatus:
    PENDING = "pending"
    PROCESSING = "processing"
    INDEXED = "indexed"
    FAILED = "failed"
    DELETING = "deleting"


class QuerySource:
    CACHE = "cache"
    HYBRID = "hybrid"
    PAGE_INDEX = "page_index"
    REASONING = "reasoning"
