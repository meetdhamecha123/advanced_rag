This is my project details

Here's what makes this architecture production-grade and failure-resistant:
The 4 RAG strategies are fully decoupled. hybrid_retriever.py (Qdrant dense+sparse), page_index_retriever.py (vectorless), reasoning_engine.py (think-first), and semantic_cache.py (CAG) each live in their own module. If one fails, the others still run — the query_service.py orchestrates them all without tight coupling.
The query data flow never short-circuits badly. Every request checks the CAG semantic cache first (sub-millisecond). On cache miss it routes through reasoning decomposition, runs Qdrant hybrid + PageIndex retrieval in parallel via asyncio.gather, reranks with a cross-encoder, then calls Gemini only once with all consolidated context.
Key architectural decisions worth noting:

loader_factory.py uses MIME detection (not file extensions) so .pdf renamed as .txt won't silently corrupt the pipeline
page_index/ is completely Qdrant-independent — it uses BM25 scoring on full stored pages, which handles queries that need long context that chunking would destroy
cache_invalidator.py handles the hardest CAG problem: when a document is re-uploaded, related cached answers are automatically expired
scripts/migrate_index.py exists because embedding model changes require full re-indexing — this is the most common production failure that people forget to plan for
streaming_handler.py is its own module because Gemini streaming + FastAPI SSE has specific async iterator wrapping that belongs isolated

# Advanced RAG System — Project Structure
# Qdrant + CAG + PageIndex + Reasoning-First + Gemini + FastAPI

```
advanced_rag/
│
├── app/
│   ├── __init__.py
│   ├── main.py                                  # FastAPI app factory, lifespan, CORS, routers
│   │
│   ├── config/
│   │   ├── __init__.py
│   │   ├── settings.py                          # Pydantic BaseSettings, env validation
│   │   ├── logging_config.py                    # Loguru structured logging setup
│   │   └── constants.py                         # Chunk sizes, thresholds, model names
│   │
│   ├── api/
│   │   └── v1/
│   │       ├── __init__.py
│   │       ├── router.py                        # Aggregate all v1 routers
│   │       ├── endpoints/
│   │       │   ├── __init__.py
│   │       │   ├── documents.py                 # Upload, index, delete, list documents
│   │       │   ├── query.py                     # Chat, streaming, single-turn Q&A
│   │       │   ├── health.py                    # Liveness + readiness probes
│   │       │   └── cache.py                     # Inspect, flush, stats for CAG cache
│   │       └── schemas/
│   │           ├── __init__.py
│   │           ├── document.py                  # Upload request/response models
│   │           ├── query.py                     # QueryRequest, StreamQueryRequest
│   │           └── response.py                  # RAGResponse, CitedAnswer, CacheHit
│   │
│   ├── core/
│   │   ├── __init__.py
│   │   ├── exceptions.py                        # Custom HTTP + pipeline exceptions
│   │   ├── middleware.py                        # Request ID, timing, error handler
│   │   └── dependencies.py                      # FastAPI Depends() providers
│   │
│   # ─────────────────────────────────────────────────────────────
│   # PIPELINE LAYER  (3 independent, composable pipelines)
│   # ─────────────────────────────────────────────────────────────
│   ├── pipelines/
│   │   ├── __init__.py
│   │   │
│   │   ├── ingestion/
│   │   │   ├── __init__.py
│   │   │   ├── pipeline.py                      # Orchestrates full ingestion flow
│   │   │   ├── document_loader.py               # Dispatches to typed loaders
│   │   │   ├── chunker.py                       # Semantic + recursive + page chunking
│   │   │   ├── metadata_extractor.py            # Title, author, page, timestamps
│   │   │   └── preprocessor.py                  # Clean, normalize, deduplicate text
│   │   │
│   │   ├── retrieval/
│   │   │   ├── __init__.py
│   │   │   ├── pipeline.py                      # Orchestrates all retrieval strategies
│   │   │   ├── hybrid_retriever.py              # Dense + Sparse (BM25) fusion
│   │   │   ├── page_index_retriever.py          # Vectorless full-page RAG retrieval
│   │   │   ├── reranker.py                      # Cross-encoder reranking pass
│   │   │   └── query_expander.py                # HyDE + multi-query generation
│   │   │
│   │   └── generation/
│   │       ├── __init__.py
│   │       ├── pipeline.py                      # Orchestrates reasoning → synthesis
│   │       ├── reasoning_engine.py              # Reasoning-first RAG (think before retrieve)
│   │       ├── answer_synthesizer.py            # Grounded answer generation
│   │       └── citation_builder.py              # Source attribution + page references
│   │
│   # ─────────────────────────────────────────────────────────────
│   # DOCUMENT LOADERS (one class per format, shared base)
│   # ─────────────────────────────────────────────────────────────
│   ├── loaders/
│   │   ├── __init__.py
│   │   ├── base_loader.py                       # Abstract BaseLoader interface
│   │   ├── pdf_loader.py                        # PyMuPDF + page-level extraction
│   │   ├── docx_loader.py                       # python-docx, preserves tables
│   │   ├── excel_loader.py                      # openpyxl, sheet/row aware
│   │   ├── image_loader.py                      # Tesseract OCR + Gemini Vision fallback
│   │   ├── txt_loader.py                        # Plain text, markdown, CSV
│   │   └── loader_factory.py                    # MIME-type → loader routing
│   │
│   # ─────────────────────────────────────────────────────────────
│   # VECTORSTORE (Qdrant local, hybrid dense + sparse)
│   # ─────────────────────────────────────────────────────────────
│   ├── vectorstore/
│   │   ├── __init__.py
│   │   ├── qdrant_client.py                     # Singleton Qdrant local connection
│   │   ├── qdrant_manager.py                    # Collection CRUD, schema, health
│   │   ├── embedder.py                          # FastEmbed / SentenceTransformers wrapper
│   │   └── sparse_encoder.py                    # BM25 / SPLADE sparse vector encoder
│   │
│   # ─────────────────────────────────────────────────────────────
│   # PAGE INDEX (vectorless RAG — stores full pages, LLM reads directly)
│   # ─────────────────────────────────────────────────────────────
│   ├── page_index/
│   │   ├── __init__.py
│   │   ├── page_indexer.py                      # Splits docs into pages, assigns IDs
│   │   ├── page_store.py                        # Disk-backed key-value page storage
│   │   └── page_retriever.py                    # BM25-based page scoring, no vectors
│   │
│   # ─────────────────────────────────────────────────────────────
│   # CACHE-AUGMENTED GENERATION (CAG)
│   # ─────────────────────────────────────────────────────────────
│   ├── cache/
│   │   ├── __init__.py
│   │   ├── semantic_cache.py                    # Cosine similarity lookup before LLM call
│   │   ├── cache_store.py                       # DiskCache backend (pluggable to Redis)
│   │   └── cache_invalidator.py                 # TTL, doc-change, manual flush logic
│   │
│   # ─────────────────────────────────────────────────────────────
│   # LLM (Gemini API + prompt management)
│   # ─────────────────────────────────────────────────────────────
│   ├── llm/
│   │   ├── __init__.py
│   │   ├── gemini_client.py                     # google-generativeai async wrapper
│   │   ├── prompt_manager.py                    # Template loader, variable injection
│   │   ├── streaming_handler.py                 # SSE streaming for FastAPI responses
│   │   └── prompt_templates/
│   │       ├── __init__.py
│   │       ├── reasoning.py                     # Think-before-retrieve system prompt
│   │       ├── synthesis.py                     # Grounded answer synthesis prompt
│   │       └── decomposition.py                 # Query decomposition prompt
│   │
│   # ─────────────────────────────────────────────────────────────
│   # REASONING ENGINE (Reasoning-First RAG)
│   # ─────────────────────────────────────────────────────────────
│   ├── reasoning/
│   │   ├── __init__.py
│   │   ├── query_decomposer.py                  # Breaks complex queries into sub-queries
│   │   ├── chain_of_thought.py                  # Step-by-step reasoning traces
│   │   ├── sub_query_handler.py                 # Parallel sub-query execution
│   │   └── answer_aggregator.py                 # Merge + deduplicate sub-answers
│   │
│   # ─────────────────────────────────────────────────────────────
│   # SERVICES (business logic, ties pipelines together)
│   # ─────────────────────────────────────────────────────────────
│   ├── services/
│   │   ├── __init__.py
│   │   ├── document_service.py                  # Upload → ingest → index orchestration
│   │   ├── query_service.py                     # Cache check → retrieve → reason → generate
│   │   └── cache_service.py                     # CAG cache admin operations
│   │
│   └── utils/
│       ├── __init__.py
│       ├── file_utils.py                        # Safe temp file handling, MIME detection
│       ├── text_utils.py                        # Token counting, text cleaning helpers
│       ├── async_utils.py                       # gather_with_concurrency, retry wrappers
│       └── validators.py                        # File size, type, content validators
│
# ─────────────────────────────────────────────────────────────────
# STORAGE (runtime data, gitignored)
# ─────────────────────────────────────────────────────────────────
├── storage/
│   ├── qdrant_data/                             # Qdrant local persistent storage
│   ├── page_index/                              # PageIndex disk store (.json shards)
│   ├── uploads/                                 # Temporary upload staging directory
│   └── cache/                                   # DiskCache CAG semantic cache
│
# ─────────────────────────────────────────────────────────────────
# TESTS
# ─────────────────────────────────────────────────────────────────
├── tests/
│   ├── __init__.py
│   ├── conftest.py                              # Shared fixtures, test Qdrant, mock Gemini
│   ├── unit/
│   │   ├── __init__.py
│   │   ├── test_loaders/
│   │   │   ├── test_pdf_loader.py
│   │   │   ├── test_excel_loader.py
│   │   │   └── test_image_loader.py
│   │   ├── test_pipeline/
│   │   │   ├── test_chunker.py
│   │   │   ├── test_hybrid_retriever.py
│   │   │   └── test_reasoning_engine.py
│   │   └── test_cache/
│   │       ├── test_semantic_cache.py
│   │       └── test_cache_invalidator.py
│   └── integration/
│       ├── __init__.py
│       ├── test_ingestion_pipeline.py
│       ├── test_rag_pipeline.py                 # End-to-end RAG flow
│       └── test_api.py                          # FastAPI TestClient full-stack tests
│
# ─────────────────────────────────────────────────────────────────
# SCRIPTS
# ─────────────────────────────────────────────────────────────────
├── scripts/
│   ├── init_qdrant.py                           # Bootstrap Qdrant collections + indexes
│   ├── benchmark.py                             # Latency + recall benchmarking script
│   └── migrate_index.py                         # Re-index on embedding model changes
│
# ─────────────────────────────────────────────────────────────────
# INFRASTRUCTURE
# ─────────────────────────────────────────────────────────────────
├── docker/
│   ├── Dockerfile
│   └── docker-compose.yml                       # App + Qdrant local volume mount
│
├── .env.example                                 # All required env vars documented
├── .gitignore
├── pyproject.toml                               # Build config, ruff/mypy settings
├── requirements.txt
└── README.md
```

---

## Architecture Decision Notes

### Why this structure never fails

| Concern | Solution |
|---|---|
| Format diversity | `loader_factory.py` routes by MIME type; each loader is isolated |
| Vectorless RAG | `page_index/` is completely independent of Qdrant |
| CAG cache miss | `query_service.py` checks cache first, falls through to full pipeline |
| Reasoning before retrieval | `reasoning_engine.py` runs CoT, then informs query_expander |
| Sub-query explosion | `sub_query_handler.py` uses `asyncio.gather` with concurrency cap |
| Qdrant schema changes | `qdrant_manager.py` owns all collection mutations; scripts/migrate_index.py handles re-indexing |
| Streaming responses | `streaming_handler.py` + FastAPI `StreamingResponse` with SSE |
| Test isolation | Qdrant fixtures use in-memory mode; Gemini is mocked |

### Data flow (query path)

```
HTTP POST /v1/query
  → query_service.py
      → semantic_cache.py          (CAG: cache hit? return immediately)
      → query_decomposer.py        (reasoning-first: break into sub-queries)
      → chain_of_thought.py        (reasoning trace generation)
      → [parallel]
          hybrid_retriever.py      (Qdrant dense + BM25 sparse fusion)
          page_index_retriever.py  (vectorless full-page scoring)
      → reranker.py                (cross-encoder final ranking)
      → answer_aggregator.py       (merge sub-query results)
      → answer_synthesizer.py      (Gemini grounded generation)
      → citation_builder.py        (source + page attribution)
      → semantic_cache.py          (store result in CAG cache)
  ← StreamingResponse (SSE)
```