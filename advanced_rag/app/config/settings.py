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
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    # Extra allowed origins for a PUBLIC deployment (Amplify URL, tunnel URL…).
    # Comma-separated in .env: CORS_EXTRA_ORIGINS=https://main.xxx.amplifyapp.com
    cors_extra_origins: str = Field(
        default="",
        description="Comma-separated extra CORS origins appended to cors_origins",
    )
    # Shared-secret gate for exposing the API publicly (Cloudflare Tunnel + Amplify).
    # EMPTY = disabled (local/tunnel-only use). When set, every /api/v1 request must
    # send `X-API-Key: <value>`; health + docs stay open so probes still work.
    api_access_key: str = Field(
        default="",
        description="If set, require X-API-Key on all /api/v1 requests",
    )
    # Where OAuth callbacks redirect the browser back to after connecting an account.
    # MUST match the origin actually serving the frontend (e.g. Vite dev = :5173,
    # `vite preview` / built app = :4173). Override with FRONTEND_URL in .env.
    frontend_url: str = Field(
        default="http://localhost:5173",
        description="Frontend origin OAuth callbacks redirect to (set FRONTEND_URL to your served port, e.g. http://localhost:4173)",
    )

    # ── Authentication ───────────────────────────────────────────────────
    # Set RAG_API_KEY to enable API key authentication on all endpoints.
    # Leave empty to disable auth (development mode).
    rag_api_key: str = Field(default="", description="API key for endpoint auth (empty = disabled)")

    # ── Single-user login (email + bcrypt hash + JWT) ─────────────────────────
    # Set BOTH auth_email and auth_password_hash to turn login on; leave either empty
    # and the API stays open (local dev). Generate the hash with:
    #     python scripts/make_password_hash.py
    auth_email: str = Field(default="", description="The one account allowed to log in")
    auth_password_hash: str = Field(default="", description="bcrypt hash of that account's password")
    auth_jwt_secret: str = Field(default="change-me-in-env", description="HS256 signing secret for session tokens")
    auth_token_expire_hours: int = Field(default=2, description="Session lifetime in hours")

    # Interactive API docs (/docs, /redoc, /openapi.json).
    # "auto" = ON locally, OFF once the deployment is public (API_ACCESS_KEY or login
    # auth configured). /openapi.json publishes every route, parameter and schema, so a
    # public backend URL would otherwise hand out a complete map of the API.
    # Force with ENABLE_API_DOCS=true / false.
    enable_api_docs: str = Field(default="auto", description="auto | true | false")
    # Paths that never require authentication (even when rag_api_key is set)
    auth_excluded_paths: list[str] = ["/api/v1/health", "/api/v1/health/ready", "/docs", "/redoc", "/openapi.json"]

    # ── LLM (OpenAI SDK → Gemini base URL) ────────────────────────────────
    gemini_api_key: str = Field(default="", description="Gemini API key (legacy single key)")
    gemini_api_key1: str = Field(default="", description="Gemini API key #1")
    gemini_api_key2: str = Field(default="", description="Gemini API key #2")
    gemini_api_key3: str = Field(default="", description="Gemini API key #3")
    gemini_api_key4: str = Field(default="", description="Gemini API key #4")
    gemini_api_key5: str = Field(default="", description="Gemini API key #5")
    gemini_api_key6: str = Field(default="", description="Gemini API key #6")
    gemini_api_key7: str = Field(default="", description="Gemini API key #7")
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    gemini_model: str = "gemini-2.0-flash"
    gemini_temperature: float = 0.3
    gemini_max_tokens: int = 1024
    gemini_timeout: int = 30
    gemini_max_retries: int = 3

    # ── Groq LLM ─────────────────────────────────────────────────────────
    groq_api_key1: str = Field(default="", description="Groq API key #1")
    groq_api_key2: str = Field(default="", description="Groq API key #2")
    groq_api_key3: str = Field(default="", description="Groq API key #3")
    groq_api_key4: str = Field(default="", description="Groq API key #4")
    groq_api_key5: str = Field(default="", description="Groq API key #5")
    groq_api_key6: str = Field(default="", description="Groq API key #6")
    groq_api_key7: str = Field(default="", description="Groq API key #7")
    groq_model: str = "llama-3.1-8b-instant"

    # ── OpenRouter LLM ────────────────────────────────────────────────────
    openrouter_api_key1: str = Field(default="", description="OpenRouter API key #1")
    openrouter_api_key2: str = Field(default="", description="OpenRouter API key #2")
    openrouter_api_key3: str = Field(default="", description="OpenRouter API key #3")
    openrouter_api_key4: str = Field(default="", description="OpenRouter API key #4")
    openrouter_api_key5: str = Field(default="", description="OpenRouter API key #5")
    openrouter_api_key6: str = Field(default="", description="OpenRouter API key #6")
    openrouter_api_key7: str = Field(default="", description="OpenRouter API key #7")
    openrouter_model: str = "google/gemma-4-31b-it:free"

    # ── NVIDIA NIM LLM ────────────────────────────────────────────────────
    nvidia_api_key: str = Field(default="", description="NVIDIA API key (nvapi-...)")
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_model: str = "deepseek-ai/deepseek-v4-flash"

    # ── AWS Bedrock (Claude) ──────────────────────────────────────────────
    aws_access_key_id: str = Field(default="", description="AWS Access Key ID for Bedrock")
    aws_secret_access_key: str = Field(default="", description="AWS Secret Access Key for Bedrock")
    aws_default_region: str = Field(default="us-east-2", description="AWS region for Bedrock")
    bedrock_model_id: str = Field(
        default="openai.gpt-oss-120b-1:0",
        description="Base gpt-oss-120b in us-east-2 (no billing). Switch to us.anthropic.claude-opus-4-6-v1 once a payment method is on the AWS account.",
    )
    bedrock_reasoning_effort: str = Field(
        default="medium",
        description="Reasoning effort (low|medium|high) for gpt-oss on important tasks "
                    "(planning, SQL, synthesis). NOTE: 'high' made gpt-oss-120b spend its "
                    "ENTIRE token budget on the hidden reasoning pass and return NO text — "
                    "the agent controller then got empty responses and stalled. 'medium' "
                    "still plans before acting but reliably leaves room to emit the answer.",
    )
    bedrock_min_max_tokens: int = Field(
        default=16384,
        description="Floor for Bedrock maxTokens. gpt-oss reasoning models burn output "
                    "tokens on a hidden reasoning pass before answering; at 'high' effort "
                    "a 4096 budget can be fully consumed by reasoning, leaving an empty "
                    "answer. Raise this if you still see 'model spent its whole token "
                    "budget on reasoning' errors.",
    )

    # ── Anthropic / Claude (via OpenAI-compatible endpoint) ───────────────
    # Temporary "better output" trial: set LLM_PROVIDER_PRIORITY=anthropic to route
    # EVERY call to claude-opus-4-8. Uses the `openai` SDK against Anthropic's
    # OpenAI-compatible base URL — no native anthropic SDK, no model routing.
    claude_api_key: str = Field(default="", description="Anthropic API key (sk-ant-…) for Claude via the OpenAI-compatible endpoint")

    # ── OpenAI (GPT reasoning models, e.g. gpt-5.6-sol) ──────────────────────
    # These models reject `temperature` and `max_tokens` outright (400); the provider
    # sends `max_completion_tokens` and never sends temperature. See openai_sol.py.
    gpt_sol_api_key: str = Field(default="", description="OpenAI API key (sk-…) for GPT reasoning models")
    openai_model: str = Field(default="gpt-5.6-sol", description="OpenAI model id")
    openai_reasoning_effort: str = Field(default="medium", description="none | low | medium | high | xhigh | max")
    openai_timeout_seconds: int = Field(default=300, description="Per-call timeout for OpenAI")
    # A KILL-SWITCH that forces anthropic-only, bypassing LLM_PROVIDER_PRIORITY. Use this to
    # flip to Claude on a container whose OS env still caches the old priority (docker restart
    # doesn't refresh compose env_file, so a NEW var like this one is read straight from .env).
    llm_use_claude: bool = Field(default=False, description="True → route EVERY call to Claude (anthropic), ignoring LLM_PROVIDER_PRIORITY")
    anthropic_model: str = Field(default="claude-opus-4-8", description="Claude model id used for every call when anthropic is the active provider")
    # Fast/cheap tier for the Opus/Haiku/Auto selector. In 'auto' mode a simple
    # question routes the WHOLE agent loop to this model; complex ones use anthropic_model.
    anthropic_model_fast: str = Field(default="claude-haiku-4-5", description="Fast Claude model (Haiku) used for simple questions under the Auto/Haiku selector")
    # Mid tier — near-Opus quality at ~40% lower cost ($3/$15 vs $5/$25 per Mtok).
    # 'auto' routes MODERATE questions here: too involved for Haiku, not deep enough for Opus.
    anthropic_model_mid: str = Field(default="claude-sonnet-5", description="Balanced Claude model (Sonnet) for moderate questions under the Auto/Sonnet selector")
    anthropic_base_url: str = Field(default="https://api.anthropic.com/v1/", description="Anthropic's OpenAI-compatible base URL")
    anthropic_timeout_seconds: int = Field(default=300, description="HTTP timeout for Claude calls (Opus can be slow on large outputs)")


    # ── LLM Gateway ───────────────────────────────────────────────────────
    llm_provider_priority: str = "groq,gemini,openrouter,nvidia"   # Groq first — fastest
    llm_key_cooldown_seconds: int = 60
    llm_max_retries_per_request: int = 3
    # Hard per-call ceiling. A provider that stalls past this is treated as a
    # failure so the gateway fails over instead of hanging the whole request.
    llm_request_timeout_seconds: int = 90

    # ── Database Communicator ─────────────────────────────────────────────
    db_encryption_key: str = Field(default="", description="Fernet key for encrypting DB credentials. Generate with: python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'")
    # Write autonomy for the NL DB agent:
    #   "confirm_all"      → every INSERT/UPDATE/DELETE/DDL needs confirmation
    #   "destructive_only" → auto-run safe writes; confirm DELETE/DROP/TRUNCATE
    #                        and any HIGH/CRITICAL-risk statement (recommended)
    #   "full"             → execute everything, no confirmation (DANGEROUS)
    db_agent_autonomy: str = Field(default="destructive_only", description="DB agent write autonomy: confirm_all | destructive_only | full")
    db_agent_max_steps: int = Field(default=6, description="Max SQL steps the agent may chain in one multi-step request")
    # F1 — RAG schema linking: above this table count, send only the top-K
    # question-relevant tables to the LLM instead of the whole schema.
    db_schema_rag_threshold: int = Field(default=15, description="Table count above which RAG schema linking kicks in")
    db_schema_rag_top_k: int = Field(default=5, description="How many relevant tables to retrieve (before FK-hop expansion)")
    # Feed a few REAL distinct example values per column into the schema the NL2SQL model
    # reads (learns value formats / enums / join keys → better SQL, charts, dashboards).
    # Off = zero sample queries run + no data values leave the DB. Governance-gated.
    db_schema_sample_values: bool = Field(default=True, description="Include per-column example values in the schema sent to the LLM")
    db_schema_sample_values_count: int = Field(default=3, description="How many distinct example values per column")

    # ── Google OAuth2 ────────────────────────────────────────────────────
    google_client_id: str = Field(default="", description="Google OAuth2 Client ID from Google Cloud Console")
    google_client_secret: str = Field(default="", description="Google OAuth2 Client Secret")
    google_redirect_uri: str = Field(default="http://localhost:8000/api/v1/integrations/callback/google", description="OAuth callback URL (must match Google Console config)")

    # ── Slack OAuth2 ─────────────────────────────────────────────────────
    slack_client_id: str = Field(default="", description="Slack App Client ID")
    slack_client_secret: str = Field(default="", description="Slack App Client Secret")
    slack_redirect_uri: str = Field(default="http://localhost:8000/api/v1/integrations/callback/slack", description="Slack OAuth callback URL")

    # ── MCP Integration Config ───────────────────────────────────────────
    oauth_encryption_key: str = Field(default="", description="Fernet key for encrypting OAuth tokens. Reuses db_encryption_key if empty.")
    mcp_confirmation_timeout_seconds: int = 300  # 5 min timeout for confirmations
    mcp_max_workflow_steps: int = 10             # Max steps in a single workflow
    mcp_write_rate_limit_per_min: int = 10       # Max write/destructive actions per user/min
    # Max think→act rounds the autonomous agent loop will run before composing a
    # final answer. Higher = more persistent (and more LLM calls). In adaptive mode
    # this is the CEILING; the loop scales down for simple asks.
    agent_max_iterations: int = 12
    # Adaptive depth: auto-pick the per-query iteration cap by complexity (snappy for
    # simple asks, deeper for multi-step ones), bounded by agent_max_iterations.
    agent_adaptive_iterations: bool = True
    # Use a tiny LLM classification (instead of keyword heuristics) to judge complexity
    # in adaptive mode. Smarter, but adds one fast LLM call before the loop starts.
    agent_adaptive_llm: bool = False
    # Persistence-until-satisfied: after the agent tries to finish, an LLM self-check
    # confirms the user's request is FULLY answered; a concrete fixable gap sends the loop
    # back for more (bounded). Adds one fast LLM call at finish for research/data tasks.
    agent_verify_completion: bool = True
    # ── Web Search (Tavily) — API-key provider, no OAuth ─────────────────
    tavily_api_key: str = Field(default="", description="Tavily web search API key (https://tavily.com)")
    # "basic" = 1 credit/search (fast); "advanced" = 2 credits (deeper crawl,
    # better relevance/extraction). Set TAVILY_SEARCH_DEPTH=advanced in .env.
    tavily_search_depth: str = Field(default="basic", description="Tavily search depth: basic | advanced")

    # ── Deep Web Research (Exa neural search + Firecrawl page parsing) ────────
    exa_api_key: str = Field(default="", description="Exa neural search API key (https://exa.ai)")
    firecrawl_api_key: str = Field(default="", description="Firecrawl page-scrape API key (https://firecrawl.dev)")
    # Budget for the deep-research planner (decompose → fan-out → reflect → repeat).
    deep_research_max_subquestions: int = Field(default=5, description="Sub-questions per plan")
    deep_research_max_rounds: int = Field(default=2, description="Search→reflect rounds (deep-till-satisfied cap)")
    deep_research_fetch_top: int = Field(default=8, description="Top pages to fully read (Firecrawl) per run")
    deep_research_max_cited: int = Field(default=12, description="Max sources cited in the answer")

    # ── PDF parsing (LlamaParse) + RAG faithfulness (the 100-PDF story) ───────
    llama_parse_api_key: str = Field(default="", description="LlamaParse API key (https://cloud.llamaindex.ai) for layout/table-aware PDF parsing")
    # auto = use LlamaParse when a key is set, else PyMuPDF. Force with 'llamaparse' / 'pymupdf'.
    pdf_parser: str = Field(default="auto", description="PDF parser: auto | llamaparse | pymupdf")
    llama_parse_result_type: str = Field(default="markdown", description="LlamaParse output: markdown | text")
    llama_parse_timeout_s: int = Field(default=180, description="Max seconds to wait for a LlamaParse job")
    # When True, answers are verified claim-by-claim against retrieved context (RAGAS-style
    # faithfulness) in the Validator — catches hallucination at 100-PDF scale. Costs one
    # extra LLM pass per answer, so it's opt-in.
    rag_faithfulness_verify: bool = Field(default=False, description="Claim-level faithfulness check in the Validator")

    # Post-answer verification (Validator + optional faithfulness). OFF by default.
    #
    # It runs AFTER the answer has finished streaming and costs 1-3 extra LLM calls
    # (~10-15s measured), during which the turn stays open. What it buys is the
    # confidence / hallucination-risk badges and the re-synthesis loop. Disabled, a turn
    # ends the moment the answer is written and no badges are produced.
    #
    # The code is retained and fully functional — flip this to true to restore it.
    rag_verify_answers: bool = Field(
        default=False,
        description="Run the post-answer Validator (confidence + hallucination badges)",
    )

    # Separate from the validator above, and ON by default, because it answers a
    # different question. The validator asks "is this grounded?" — expensive, and it
    # passes a truncated answer whose every word is faithful. This asks "did the answer
    # do what was asked?", which is the failure users actually notice (a request for
    # every chapter returning one chapter). Most checks are pattern-level and free; an
    # LLM judge runs only on genuinely complex requests, and both fail open.
    rag_check_satisfaction: bool = Field(
        default=True,
        description="Re-check that the answer addresses the full question, and retry once with the gaps named",
    )

    # ── Quality Strategies ────────────────────────────────────────────────
    moa_enabled: bool = True           # Mixture of Agents (multi-provider drafts)
    moa_min_providers: int = 2         # Min providers needed to activate MoA
    moa_max_providers: int = 3         # Max providers to query in parallel
    self_reflection_enabled: bool = True  # Self-critique and rewrite loop
    quality_strategies_query_types: str = "analytical,multi_hop,summary"  # Query types that use strategies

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
    # DB-agent schema linking: use ChromaDB semantic table retrieval. When True, Chroma
    # is configured to REUSE the cached sentence-transformers model above — NOT Chroma's
    # default ONNX embedder, which downloads a separate ~79 MB model from S3 and
    # re-triggers on every query (slow / network-hammering). When False (default), a
    # dependency-free lexical fallback is used: always works, zero downloads.
    schema_linker_use_chroma: bool = False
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
    # Disabled by default. Set CACHE_ENABLED=true (env) to turn it back on.
    cache_enabled: bool = False
    cache_dir: str = str(STORAGE_DIR / "cache")
    cache_similarity_threshold: float = 0.92
    cache_ttl_seconds: int = 86400  # 24 hours
    cache_max_size: int = 10000

    # ── PageIndex ────────────────────────────────────────────────────────
    page_index_dir: str = str(STORAGE_DIR / "page_index")

    # ── GraphRAG (knowledge graph) ───────────────────────────────────────
    graphrag_enabled: bool = False
    graph_dir: str = str(STORAGE_DIR / "graph")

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

    # ── Redis (optional cross-worker shared state) ───────────────────────
    # When set (e.g. redis://redis:6379/0), the confirmation gate and other
    # shared state become visible across uvicorn workers. Unset = in-memory.
    redis_url: Optional[str] = None

    # ── Observability (OpenTelemetry tracing) ────────────────────────────
    # When enabled, spans are exported via OTLP to the collector at
    # OTEL_EXPORTER_OTLP_ENDPOINT (default http://localhost:4317).
    otel_enabled: bool = False
    otel_service_name: str = "advanced-rag"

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


# Routing switches that must be changeable by editing .env + `docker restart`, WITHOUT
# recreating the container. Docker bakes env_file values into the process environment at
# create time, and pydantic-settings ranks the process env ABOVE the .env file — so a
# stale container would otherwise ignore edits to these forever. Re-reading them from the
# file makes the deploy flow we actually use (docker cp .env + restart) authoritative.
_ENV_FILE_WINS = ("llm_use_claude", "llm_provider_priority")


def _read_env_file(path: str = ".env") -> dict[str, str]:
    """Minimal KEY=value parse of .env (no interpolation, skips blanks/#comments)."""
    out: dict[str, str] = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                out[k.strip().lower()] = v.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    except Exception:
        pass
    return out


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings singleton. Reset with get_settings.cache_clear()."""
    s = Settings()
    file_vals = _read_env_file()
    for key in _ENV_FILE_WINS:
        if key in file_vals:
            raw = file_vals[key]
            try:
                val = raw.lower() in ("1", "true", "yes", "on") if isinstance(
                    getattr(s, key, None), bool) else raw
                object.__setattr__(s, key, val)
            except Exception:
                pass
    return s
