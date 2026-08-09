"""
FastAPI application factory with lifespan management.
This is the entry point — all startup/shutdown hooks live here.
"""

import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from loguru import logger

from app.config.logging_config import setup_logging
from app.config.settings import get_settings
from app.core.middleware import register_middleware
from app.api.v1.router import router as v1_router

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan — runs startup logic before yield, shutdown after.
    All heavy initialization (DB, Qdrant, models) happens here.
    """
    # ── STARTUP ───────────────────────────────────────────────────────────
    setup_logging()
    logger.info(f"🚀 Starting {settings.app_name} v{settings.app_version} ({settings.environment})")

    # Ensure storage directories exist
    from pathlib import Path
    for dir_path in [
        settings.upload_dir,
        settings.qdrant_path,
        settings.page_index_dir,
        settings.cache_dir,
    ]:
        Path(dir_path).mkdir(parents=True, exist_ok=True)
    logger.info("📁 Storage directories OK")

    # Initialize SQLite database (create tables if needed)
    from app.db.database import init_db
    await init_db()
    logger.info("🗄️  SQLite database OK")

    # Initialize DB Comm Metadata Store
    import asyncio
    from app.database_comm.metadata_store import init_db as init_metadata_db
    await asyncio.to_thread(init_metadata_db)
    logger.info("🗄️  Metadata store OK")

    # Initialize Qdrant collection (create if needed)
    qdrant_reset = False
    try:
        from app.vectorstore.qdrant_manager import QdrantManager
        qdrant_mgr = QdrantManager()
        qdrant_reset = await qdrant_mgr.ensure_collection()
        logger.info("🔷 Qdrant collection OK")
    except Exception as e:
        logger.warning(f"⚠️  Qdrant init skipped: {e}")

    # Warm the local ML models OFF the request path.
    #
    # Both are lazy-loaded on first use, so whichever user asks the first question after
    # a restart pays for it: measured 12.0s for the reranker cross-encoder and ~9s for
    # the embedder. Loading here moves that cost to boot, where nobody is waiting.
    # Best-effort: a failure must never stop the app from serving.
    try:
        import asyncio as _asyncio

        def _warm_models() -> None:
            try:
                from app.vectorstore.embedder import Embedder
                Embedder().embed_query("warmup")
            except Exception as e:
                logger.debug(f"embedder warmup skipped: {e}")
            try:
                from app.pipelines.retrieval.reranker import Reranker
                Reranker()._load_model()
            except Exception as e:
                logger.debug(f"reranker warmup skipped: {e}")
            logger.info("🔥 Local models warm (embedder + reranker)")

        _asyncio.create_task(_asyncio.to_thread(_warm_models))
    except Exception as e:
        logger.warning(f"⚠️  Model warmup not scheduled: {e}")

    logger.info(f"✅ Ready → http://{settings.host}:{settings.port}/docs")

    # Recover stale documents from a previous server crash/restart
    try:
        from app.api.v1.endpoints.documents import recover_stale_processing_documents
        recovered = await recover_stale_processing_documents()
        if recovered:
            logger.warning(f"🔄 Recovered {recovered} stale document(s) — re-queued for ingestion")
    except Exception as e:
        logger.warning(f"⚠️  Startup recovery check failed: {e}")

    # Re-ingest documents whose vectors have vanished (collection recreated, volume
    # wiped, stray delete). Without this they keep a green "indexed" badge while every
    # retrieval over them silently returns nothing.
    try:
        from app.api.v1.endpoints.documents import reconcile_indexed_documents
        if qdrant_reset:
            logger.warning(
                "🔷 Qdrant collection was (re)created — every indexed document lost its "
                "vectors and will be re-ingested."
            )
        repaired = await reconcile_indexed_documents()
        if repaired:
            logger.warning(f"🔄 Re-indexing {repaired} document(s) with missing vectors")
    except Exception as e:
        logger.warning(f"⚠️  Vector reconciliation failed: {e}")

    yield  # ← Application runs here

    # ── SHUTDOWN ──────────────────────────────────────────────────────────
    logger.info("Shutting down application...")

    from app.db.database import close_db
    await close_db()
    logger.info("Database connection closed")

    try:
        from app.vectorstore.qdrant_client import QdrantConnection
        await QdrantConnection().close()
        logger.info("Qdrant connection closed")
    except Exception:
        pass

    logger.info("Application shutdown complete")


def _docs_enabled() -> bool:
    """Should /docs, /redoc and /openapi.json be served?

    Default "auto": on for local development, OFF as soon as the backend is publicly
    reachable — i.e. once API_ACCESS_KEY or login auth is configured. Those endpoints
    publish the complete API surface (every route, parameter and schema), so anyone who
    learns the backend URL gets a map of it, even though the data endpoints themselves
    are gated. Set ENABLE_API_DOCS=true to force them on, false to force them off.
    """
    mode = str(getattr(settings, "enable_api_docs", "auto")).strip().lower()
    if mode in ("true", "1", "yes", "on"):
        return True
    if mode in ("false", "0", "no", "off"):
        return False
    is_public = bool(settings.api_access_key) or bool(
        settings.auth_email and settings.auth_password_hash
    )
    return not is_public


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="""
## Advanced RAG System

Production-grade Retrieval-Augmented Generation backend.

### Features
- 📄 **Document Management** — Upload, index, and manage PDF, DOCX, XLSX, CSV, TXT, images
- 🔍 **Hybrid Search** — Dense (semantic) + Sparse (BM25) vector retrieval via Qdrant
- 📑 **Page Index** — Vectorless full-page retrieval for long-context queries
- 🧠 **Reasoning-First RAG** — Query decomposition before retrieval
- ⚡ **Semantic Cache** — Sub-millisecond hits for repeated queries (CAG)
- 🌊 **Streaming** — Real-time SSE streaming for LLM responses
        """,
        docs_url="/docs" if _docs_enabled() else None,
        redoc_url="/redoc" if _docs_enabled() else None,
        openapi_url="/openapi.json" if _docs_enabled() else None,
        lifespan=lifespan,
    )

    # ── API key gate (public deployments) ─────────────────────────────────
    # When API_ACCESS_KEY is set, every /api/v1 call must carry `X-API-Key`.
    # Without it the backend is wide open — anyone with the URL could drive the
    # agent's Gmail/Drive/Slack tools and burn LLM tokens. Health, docs and the
    # OAuth callbacks stay unauthenticated (probes + provider redirects need them).
    if settings.api_access_key:
        from starlette.middleware.base import BaseHTTPMiddleware
        from starlette.responses import JSONResponse

        _OPEN_PREFIXES = (
            f"{settings.api_v1_prefix}/health",
            f"{settings.api_v1_prefix}/integrations/callback",
        )

        # Requests from the loopback interface or a PRIVATE address are, by definition,
        # from this machine / the Docker bridge — the SSH tunnel and the local dev
        # frontend (which reaches the container as the bridge gateway, e.g. 172.18.0.1,
        # NOT 127.0.0.1). The gate exists to protect the PUBLICLY exposed backend
        # (Cloudflare tunnel + Amplify); public traffic always arrives with a forwarding
        # header, which we treat as non-local regardless of the socket address.
        import ipaddress

        def _is_private(host: str) -> bool:
            try:
                ip = ipaddress.ip_address(host)
                return ip.is_loopback or ip.is_private or ip.is_link_local
            except ValueError:
                return host in ("localhost", "")

        class APIKeyMiddleware(BaseHTTPMiddleware):
            async def dispatch(self, request, call_next):
                path = request.url.path
                client_host = (request.client.host if request.client else "") or ""
                # A forwarding header means it came through a proxy/tunnel → not local.
                forwarded = request.headers.get("x-forwarded-for") or request.headers.get("cf-connecting-ip")
                is_local = _is_private(client_host) and not forwarded
                needs_key = (
                    path.startswith(settings.api_v1_prefix)
                    and not path.startswith(_OPEN_PREFIXES)
                    and request.method != "OPTIONS"        # let CORS preflight through
                    and not is_local
                )
                if needs_key:
                    sent = request.headers.get("x-api-key") or request.query_params.get("api_key")
                    if not secrets.compare_digest(str(sent or ""), settings.api_access_key):
                        return JSONResponse({"detail": "Invalid or missing API key"}, status_code=401)
                return await call_next(request)

        app.add_middleware(APIKeyMiddleware)

    # ── Login auth (email + password → JWT) ───────────────────────────────
    # Added BEFORE CORSMiddleware so CORS ends up OUTERMOST: a 401 from here still
    # carries the CORS headers, otherwise the browser reports a confusing CORS error
    # instead of the real "not authenticated". No-ops unless AUTH_EMAIL and
    # AUTH_PASSWORD_HASH are both set.
    from app.core.login_auth import LoginAuthMiddleware
    app.add_middleware(LoginAuthMiddleware, api_prefix=settings.api_v1_prefix)

    # ── CORS ──────────────────────────────────────────────────────────────
    _extra = [o.strip() for o in settings.cors_extra_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins + _extra,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-RateLimit-Remaining", "X-RateLimit-Total", "X-RateLimit-Status", "X-Request-ID", "X-Process-Time-Ms"],
    )

    # ── GZip compression for responses > 1KB ─────────────────────────────
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    # ── Custom middleware (request ID, timing, error handlers) ────────────
    register_middleware(app)

    # ── API Routers ───────────────────────────────────────────────────────
    app.include_router(v1_router, prefix=settings.api_v1_prefix)

    # ── OpenTelemetry tracing (no-op unless OTEL_ENABLED=true) ─────────────
    from app.observability.tracing import setup_tracing
    setup_tracing(app)

    # ── Prometheus metrics (conventional root path, outside /api/v1) ───────
    from app.observability.prometheus import setup_prometheus, render_latest
    from fastapi import Response as _Response
    setup_prometheus()

    @app.get("/metrics", include_in_schema=False)
    async def metrics():
        payload, content_type = render_latest()
        return _Response(content=payload, media_type=content_type)

    # ── Root redirect ─────────────────────────────────────────────────────
    @app.get("/", include_in_schema=False)
    async def root():
        return {
            "name": settings.app_name,
            "version": settings.app_version,
            "docs": "/docs",
            "health": f"{settings.api_v1_prefix}/health",
        }

    return app


# ── Application instance (used by uvicorn) ────────────────────────────────
app = create_app()
