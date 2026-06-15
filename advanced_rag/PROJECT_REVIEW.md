# Advanced RAG — Project Review

*Analysis of the actual codebase as of 2026-06-14. Covers what's built, concrete improvements, and new feature ideas.*

---

## 1. What this project actually is

Despite the `CLAUDE.md` brief describing an "AI Agent + MCP" assistant, the real codebase is a **mature, full-stack Advanced RAG platform** that has *also* grown an MCP/integrations layer on top. The two visions have merged. Concretely, you have:

- **FastAPI async backend** with an app factory, lifespan startup (storage dirs, SQLite init, Qdrant collection, stale-doc recovery), GZip, CORS, request-ID/timing middleware.
- **Multi-format ingestion** — PDF, DOCX, XLSX, TXT, image (Tesseract OCR), routed by MIME type via `loader_factory`, then preprocess → chunk → embed (`BAAI/bge-m3`, 1024-dim) → stored in **Qdrant (dense + sparse hybrid)** *and* a vectorless **PageIndex (BM25)**.
- **Retrieval pipeline** — parallel hybrid + PageIndex via `asyncio.gather`, dedup, cross-encoder rerank, plus an in-memory "warm cache" fast path that skips Qdrant entirely.
- **LangGraph multi-agent orchestrator** — `intent_parser → router → reasoning → decomposition → retrieval → synthesis → validator`, with a validator→synthesis **retry loop** and a separate **DAG executor** (wave-based parallel tasks) for multi-task queries.
- **LLM Gateway** — multi-provider failover (Gemini, Groq, OpenRouter, NVIDIA, Bedrock), round-robin **key-pool rotation**, per-provider **circuit breakers**, task-based model routing, and a metrics collector.
- **Semantic cache (CAG)**, **multi-turn chat** with token-budgeted history (SQLite), **confidence scoring / hallucination risk / thinking-step traces**, and **DuckDB database federation** with a DB-chat interface.
- **MCP integrations** — Gmail / Drive / Docs / Sheets / Slack with OAuth2 (Fernet-encrypted tokens), a workflow orchestrator, a **human-in-the-loop confirmation gate**, and an **audit log**.
- **React + Vite + MUI + Zustand frontend** — Chat, Documents, Database, Workspace, Monitoring, Settings, Integrations, and MCPChat pages, with streaming, citations, a document viewer, and a thinking panel.

This is genuinely impressive and well above typical RAG demos. The notes below assume you want to take it toward production.

---

## 2. Concrete issues found in the code

### High priority

1. **Dead duplicate directories.** `app/orchestration/orchestration/`, `app/agents/strategies/strategies/`, and `app/tools/tools/` mirror their parents and are **never imported** (verified by grep). They're confusing and create a real risk of editing the wrong copy. Delete them.

2. **Dependency management is undefined.** There is **no `requirements.txt`**, and `pyproject.toml` declares **no `[project.dependencies]`** at all. The build backend is also set to `setuptools.backends.legacy:build`, which is not a valid backend string (should be `setuptools.build_meta`). The environment is currently unreproducible — a fresh clone can't be installed deterministically.

3. **No containerization or CI.** `IMPLEMENTATION.md`/`CLAUDE.md` promise "Dockerized microservices," but there's only a Windows-only `run.bat` — no Dockerfile, no docker-compose, no GitHub Actions. This blocks portable deploys and automated checks.

4. **Stale `.env.example`.** It documents a single `GEMINI_API_KEY`, but the gateway expects numbered keys (`GEMINI_API_KEY1..7`), plus Groq/OpenRouter/NVIDIA/Bedrock keys, `LLM_PROVIDER_PRIORITY`, `RAG_API_KEY`, `OAUTH_ENCRYPTION_KEY`/`DB_ENCRYPTION_KEY`, OAuth client IDs/secrets, and `MCP_MAX_WORKFLOW_STEPS`. A new dev cannot configure the system from it.

5. **OAuth identity is spoofable.** `POST /mcp/execute` and `/mcp/workflow` take `user_id` **from the request body** and use it to look up that user's stored Google/Slack tokens. With only a single shared `RAG_API_KEY` (and no per-user auth binding), anyone who can call the API can act as *any* connected user. This is the most serious security gap given the layer sends email and deletes files. Bind `user_id` to an authenticated identity (JWT/session), never trust it from the body.

### Medium priority

6. **In-memory singletons won't survive horizontal scaling.** The confirmation gate, `SessionManager`, metrics collector, key-pool cooldowns, and warm cache are all process-local module singletons. Run more than one uvicorn worker and confirmations/metrics/cooldowns desync across processes. This is exactly where the `CLAUDE.md` "Redis" recommendation belongs — move shared state to Redis before scaling out.

7. **Test coverage is thin relative to complexity.** Tests exist only for loaders, cache store, chunker, preprocessor, page store, and the sparse encoder. There are **no tests** for the agents, the LangGraph pipeline, the DAG executor, the LLM gateway/failover, the services, the API endpoints, or — critically — the **OAuth/MCP destructive-action path**. For a system that sends email and deletes Drive files, that path needs tests and a dry-run mode most of all.

8. **SQLite + no migrations.** Everything (document metadata, chat, OAuth tokens, audit, MCP executions) lives in SQLite with schema created via `create_all`. There's already migration debt — `ChatSession` carries a "legacy column ... will be migrated" comment. Adopt **Alembic** now, and plan the **PostgreSQL** move the brief calls for; SQLite will bottleneck on concurrent writes.

9. **Intent routing is purely lexical.** `RouterAgent` classifies by set-intersection on lowercased words. It's fast and zero-cost, but brittle (misspellings, paraphrases, multilingual queries fall straight to "factual"). Consider a cheap embedding-similarity or small-model fallback when no keywords match.

10. **Dedup key is a prefix.** `RetrievalPipeline._deduplicate` keys on the first 200 lowercased chars. Templated/boilerplate documents that share a heading can have distinct chunks collapsed. Consider a hash of normalized full content or a similarity threshold.

### Low priority / polish

11. **Style drift.** The RAG core is polished and well-documented; the newer integrations layer (e.g. `confirmation_gate.py`) is dense one-liners with semicolons. Run `ruff format` and align the layers.

12. **Repeated in-function imports** (`import time as _time`, `from pathlib import Path`) inside hot loops in the gateway — harmless but noisy; hoist them.

13. **CORS + credentials.** `allow_credentials=True` with configurable origins is fine, but make sure production never resolves `cors_origins` to `*`.

---

## 3. Recommended improvements (engineering)

- **Reproducibility & deploy:** add `requirements.txt`/locked deps + populate `pyproject` deps, fix the build backend, add a `Dockerfile` + `docker-compose` (api, Qdrant, Redis, Postgres), and a minimal CI (ruff, mypy, pytest).
- **Durable async ingestion:** the lifespan "recover stale processing documents" hook implies in-process ingestion that can be lost on crash. Move ingestion to a durable queue (**ARQ** or Celery + Redis) with retries and visible job status.
- **Shared state in Redis:** confirmation gate, metrics, key cooldowns, semantic cache (the cache layer is already described as "Redis-compatible for future migration").
- **Real observability:** you already collect provider metrics and thinking steps — export them via **OpenTelemetry traces + a Prometheus `/metrics`** endpoint so the Monitoring page reflects live infra, not just per-request data.
- **RAG evaluation harness:** you have per-answer confidence scoring but no offline/regression eval. Add a **RAGAS-style** suite (faithfulness, context precision/recall) wired to a golden Q&A set, so retrieval/prompt changes are measurable.
- **Security hardening for MCP:** JWT-bound `user_id`, per-action scopes, rate limits on write actions, and a **dry-run / preview mode** that renders the exact email/file change before the confirmation gate.

---

## 4. New feature ideas

Ranked roughly by impact-to-effort given what already exists.

1. **Unify RAG answers with MCP actions (the flagship feature).** You have both halves — a RAG pipeline that produces grounded answers + citations, and an MCP layer that can send email, write Sheets, post to Slack. Today they live in separate chat surfaces. Wire the orchestrator so a single prompt like *"Find the Q1 report, summarize it, and email finance"* flows retrieval → synthesis → confirmation-gated MCP workflow. This is the original `CLAUDE.md` vision and you're one integration away from it.

2. **Citation-grounded viewer highlighting.** You already have `DocumentViewer` + `CitationCard` + page numbers in citations. Make clicking a citation jump to the page and highlight the source span. Huge trust/UX win for almost free.

3. **Long-term user memory.** Persist salient facts/preferences across chat sessions in a small vector store, and inject them into synthesis. Turns the assistant from per-session to genuinely personal.

4. **Export answers as documents.** Reuse the existing Sheets/Docs/Drive write tools to "Export this answer to a Google Doc" or "Push this table to a Sheet" — closes the loop from question to deliverable.

5. **Scheduled digests.** "Summarize new documents every morning" or "weekly Slack digest of what changed" — fits a scheduled-task runner and showcases the RAG+MCP combination.

6. **Auto re-ingestion via Drive webhooks.** Watch connected Drive folders and re-index on change, with the existing cache-invalidation hook firing automatically.

7. **GraphRAG / knowledge-graph layer.** Already on your long-term list; extract entities/relations at ingestion and add a graph-traversal retrieval strategy for multi-hop questions (you already route a `multi_hop` query type).

8. **Retrieval A/B testing dashboard.** You have a Monitoring page and pluggable strategies — let users compare hybrid vs. PageIndex vs. reranked side by side on the same query, with the eval metrics from §3.

9. **Multimodal Q&A.** OCR exists; add native Gemini-Vision understanding of figures/tables/charts so users can ask about a diagram, not just its extracted text.

10. **Cost & token budgeting.** Extend the metrics collector to track per-provider token spend and surface a per-query cost, with optional budget caps.

---

## 5. Bottom line

The core RAG engine is strong, thoughtfully designed, and ahead of most comparable projects. The biggest risks are **operational** (no reproducible deps, no containers/CI, single-process in-memory state, SQLite without migrations) and **security** (spoofable `user_id` on a layer that performs destructive actions), not architectural. Fix those, add tests around the MCP write path, then pursue the **RAG-answer → MCP-action unification** — that's where this project becomes the assistant the brief describes.
