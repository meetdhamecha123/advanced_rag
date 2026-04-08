# Advanced RAG System — Implementation Roadmap

> **System**: Qdrant + CAG + PageIndex + Reasoning-First + Gemini + FastAPI  
> **Python**: >= 3.11 | **Architecture**: Modular Pipeline | **Vector DB**: Qdrant (local)

---

## Table of Contents

1. [Architecture Overview](#architecture-overview)
2. [Module Responsibilities](#module-responsibilities)
3. [Data Flow Diagrams](#data-flow-diagrams)
4. [Phase-by-Phase Development Plan](#phase-by-phase-development-plan)
5. [Key Design Decisions](#key-design-decisions)
6. [Scalability & Optimization Strategies](#scalability--optimization-strategies)
7. [Future Enhancements](#future-enhancements)

---

## Architecture Overview

```mermaid
graph TB
    subgraph API["API Layer (FastAPI)"]
        A1["/v1/documents"] --> SVC
        A2["/v1/query"] --> SVC
        A3["/v1/cache"] --> SVC
        A4["/health"] --> SVC
    end

    subgraph SVC["Service Layer"]
        S1["document_service.py"]
        S2["query_service.py"]
        S3["cache_service.py"]
    end

    subgraph PIPE["Pipeline Layer"]
        P1["Ingestion Pipeline"]
        P2["Retrieval Pipeline"]
        P3["Generation Pipeline"]
    end

    subgraph STORE["Storage Layer"]
        V1["Qdrant (dense+sparse)"]
        V2["PageIndex (BM25)"]
        V3["DiskCache (CAG)"]
        V4["SQLite (metadata)"]
    end

    subgraph LLM_LAYER["LLM Layer"]
        L1["Gemini Client"]
        L2["Prompt Manager"]
        L3["Streaming Handler"]
    end

    SVC --> PIPE
    PIPE --> STORE
    PIPE --> LLM_LAYER
```

### Core Principles

| Principle | Implementation |
|---|---|
| **Decoupled Strategies** | 4 independent RAG strategies (Hybrid, PageIndex, Reasoning, CAG) — each isolated, any can fail without breaking others |
| **MIME-based Loading** | `loader_factory.py` routes by detected MIME type, not file extension |
| **Parallel Retrieval** | `asyncio.gather` runs Qdrant hybrid + PageIndex in parallel |
| **Cache-First** | Every query checks semantic cache before hitting the pipeline |
| **Streaming-Native** | SSE streaming via `StreamingResponse` for real-time answers |

---

## Module Responsibilities

### `app/config/`
- **settings.py**: Pydantic `BaseSettings` loading from `.env` — all config centralized
- **logging_config.py**: Loguru structured JSON logging with request ID correlation
- **constants.py**: Chunk sizes, similarity thresholds, model names — no magic numbers

### `app/api/v1/`
- **endpoints/documents.py**: Upload, list, get-by-ID, delete documents
- **endpoints/query.py**: Single-turn Q&A, streaming chat, document-filtered queries
- **endpoints/health.py**: Liveness probe + readiness probe (checks Qdrant + Gemini)
- **endpoints/cache.py**: Cache stats, inspection, manual flush
- **schemas/**: Pydantic request/response models for every endpoint

### `app/core/`
- **exceptions.py**: Custom exception hierarchy (DocumentNotFound, EmbeddingError, LLMError)
- **middleware.py**: Request ID injection, request timing, global error handler
- **dependencies.py**: FastAPI `Depends()` providers for services, DB sessions

### `app/pipelines/`
- **ingestion/**: Load → Preprocess → Chunk → Embed → Store (Qdrant + PageIndex)
- **retrieval/**: Query Expand → Hybrid Search → PageIndex Search → Rerank → Merge
- **generation/**: Reasoning → Context Assembly → Gemini Synthesis → Citation Building

### `app/loaders/`
- One loader per format, all inherit from `BaseLoader`
- `loader_factory.py` dispatches by MIME type detected via `python-magic`

### `app/vectorstore/`
- Qdrant local singleton connection
- Collection CRUD, schema management
- Dense embedder (FastEmbed) + Sparse encoder (BM25/SPLADE)

### `app/page_index/`
- Completely Qdrant-independent
- Stores full pages, retrieves via BM25 scoring
- Handles queries needing long context that chunking destroys

### `app/cache/`
- Semantic cache: cosine similarity lookup before LLM call
- DiskCache backend (upgradable to Redis)
- Automatic invalidation on document re-upload

### `app/llm/`
- Gemini async wrapper with retry (tenacity)
- Prompt template system with variable injection
- SSE streaming handler isolated from business logic

### `app/reasoning/`
- Query decomposition into sub-queries
- Chain-of-thought reasoning traces
- Parallel sub-query execution with concurrency cap
- Answer aggregation and deduplication

### `app/services/`
- **document_service.py**: Orchestrates upload → ingestion → indexing
- **query_service.py**: Cache → Reasoning → Retrieve → Generate → Cache store
- **cache_service.py**: Admin operations for CAG cache

---

## Data Flow Diagrams

### Ingestion Flow

```
Upload File (POST /v1/documents)
  → MIME detection (loader_factory.py)
  → Dispatch to typed loader (pdf/docx/excel/txt/image)
  → Preprocessing (clean, normalize, deduplicate)
  → Metadata extraction (title, author, pages, timestamps)
  → Dual chunking:
      ├─ Semantic/Recursive chunks → Embed → Qdrant (dense + sparse vectors)
      └─ Full pages → PageIndex (BM25-indexed, disk-backed)
  → Store metadata in SQLite
  → Invalidate related CAG cache entries
  → Return document_id + metadata
```

### Query Flow

```
POST /v1/query { query, document_id? }
  → semantic_cache.py    (CAG: cache hit? return immediately)
  → query_decomposer.py  (reasoning-first: break complex query into sub-queries)
  → chain_of_thought.py  (generate reasoning trace)
  → [parallel via asyncio.gather]
      ├─ hybrid_retriever.py      (Qdrant dense + BM25 sparse fusion)
      └─ page_index_retriever.py  (vectorless full-page BM25 scoring)
  → reranker.py           (cross-encoder re-ranking)
  → answer_aggregator.py  (merge sub-query results)
  → answer_synthesizer.py (Gemini grounded generation)
  → citation_builder.py   (source + page attribution)
  → semantic_cache.py     (store result for future lookups)
  ← StreamingResponse (SSE) or JSON response
```

---

## Phase-by-Phase Development Plan

### Phase 1: Foundation & Configuration (Current)
> **Goal**: Bootable FastAPI app with config, logging, middleware, health checks

**Steps**:
1. Create project directory structure (all `__init__.py` files)
2. Implement `settings.py` with Pydantic BaseSettings
3. Implement `logging_config.py` with Loguru
4. Implement `constants.py` with all thresholds
5. Create `main.py` with FastAPI app factory + lifespan
6. Add `middleware.py` (request ID, timing, error handling)
7. Add `exceptions.py` custom exception hierarchy
8. Implement `/health` endpoint (liveness + readiness)
9. Create `.env.example` with all required env vars
10. Create `.gitignore` and `pyproject.toml`

**Deliverable**: Running FastAPI app at `http://localhost:8000` with `/health` and `/docs`

---

### Phase 2: Document Loaders & SQLite Metadata
> **Goal**: Load any supported format, store metadata in SQLite

**Steps**:
1. Implement `base_loader.py` abstract interface
2. Implement `pdf_loader.py` (PyMuPDF, page-level)
3. Implement `docx_loader.py` (python-docx, tables)
4. Implement `excel_loader.py` (openpyxl + DuckDB for CSV)
5. Implement `txt_loader.py` (plain text, markdown, CSV)
6. Implement `image_loader.py` (Tesseract OCR + Gemini Vision)
7. Implement `loader_factory.py` (MIME routing)
8. Create SQLite metadata store (document CRUD)
9. Implement document endpoints (upload, list, get, delete)

**Deliverable**: Upload any document → metadata stored → full text extracted

---

### Phase 3: Ingestion Pipeline & Vector Store
> **Goal**: Chunk documents, generate embeddings, store in Qdrant + PageIndex

**Steps**:
1. Implement `preprocessor.py` (text cleaning, normalization)
2. Implement `chunker.py` (recursive + semantic chunking)
3. Implement `metadata_extractor.py`
4. Implement `embedder.py` (FastEmbed wrapper)
5. Implement `sparse_encoder.py` (BM25 sparse vectors)
6. Implement `qdrant_client.py` (singleton connection)
7. Implement `qdrant_manager.py` (collection CRUD)
8. Implement `page_indexer.py` + `page_store.py`
9. Wire up `ingestion/pipeline.py` orchestrator
10. Integrate with document upload endpoint

**Deliverable**: Upload → Chunk → Embed → Store in Qdrant + PageIndex

---

### Phase 4: Retrieval Pipeline
> **Goal**: Multi-strategy retrieval with reranking

**Steps**:
1. Implement `hybrid_retriever.py` (dense + sparse fusion)
2. Implement `page_index_retriever.py` (BM25 full-page)
3. Implement `query_expander.py` (HyDE + multi-query)
4. Implement `reranker.py` (cross-encoder)
5. Wire up `retrieval/pipeline.py` (parallel strategies + merge)

**Deliverable**: Query → Parallel retrieval → Reranked results

---

### Phase 5: Generation Pipeline & LLM
> **Goal**: Reasoning-first generation with citations and streaming

**Steps**:
1. Implement `gemini_client.py` (async wrapper + retry)
2. Implement `prompt_manager.py` + prompt templates
3. Implement `reasoning_engine.py` + `chain_of_thought.py`
4. Implement `query_decomposer.py` + `sub_query_handler.py`
5. Implement `answer_synthesizer.py` + `citation_builder.py`
6. Implement `answer_aggregator.py`
7. Implement `streaming_handler.py` (SSE)
8. Wire up `generation/pipeline.py`

**Deliverable**: Context → Reasoning → Gemini → Cited answer (streaming)

---

### Phase 6: CAG Cache & Full Integration
> **Goal**: Semantic caching, full query flow, production hardening

**Steps**:
1. Implement `semantic_cache.py` (cosine similarity lookup)
2. Implement `cache_store.py` (DiskCache backend)
3. Implement `cache_invalidator.py` (TTL + doc-change)
4. Wire up `query_service.py` (full flow: cache → retrieve → generate → cache)
5. Implement `document_service.py` (full orchestration)
6. Implement query endpoint with streaming
7. Add cache admin endpoints
8. Implement DuckDB integration for CSV/Excel querying
9. End-to-end testing

**Deliverable**: Complete RAG system with all strategies operational

---

## Key Design Decisions

### 1. Qdrant Local over FAISS/Chroma
- **Why**: Qdrant supports native hybrid search (dense + sparse in same collection), persistent storage, filtering, and has a production-grade gRPC API
- **Trade-off**: Slightly heavier than FAISS, but avoids the "FAISS has no metadata filtering" problem

### 2. MIME Detection over File Extension
- **Why**: A .pdf renamed to .txt would silently corrupt the pipeline. MIME detection via `python-magic` catches this
- **Production Impact**: Eliminates an entire class of silent data corruption bugs

### 3. PageIndex (Vectorless RAG)
- **Why**: Some queries need full-page context that chunking destroys (e.g., "summarize page 5")
- **Design**: Completely independent of Qdrant — uses BM25 scoring on stored pages

### 4. Cache-Augmented Generation (CAG)
- **Why**: Repeated queries to the same document shouldn't hit the LLM
- **Invalidation**: Document re-upload automatically expires related cached answers

### 5. Reasoning-First RAG
- **Why**: Complex queries benefit from decomposition before retrieval
- **Flow**: Think → Decompose → Retrieve per sub-query → Aggregate → Synthesize

### 6. DiskCache over Redis
- **Why**: Zero infrastructure overhead for single-node deployment. Interface is Redis-compatible for future migration

### 7. FastEmbed as Primary Embedder
- **Why**: Qdrant-native, quantized, 10x faster than sentence-transformers for inference
- **Fallback**: sentence-transformers available for cross-encoder reranking

---

## Scalability & Optimization Strategies

| Strategy | Implementation |
|---|---|
| **Async Everything** | All I/O operations use async/await. Qdrant client is async. Gemini calls are async |
| **Parallel Retrieval** | `asyncio.gather` runs hybrid + PageIndex in parallel with concurrency cap |
| **Connection Pooling** | Qdrant client singleton, Gemini client singleton with session reuse |
| **Batch Embedding** | Documents are embedded in batches (configurable batch size) |
| **Streaming Responses** | SSE streaming reduces time-to-first-token for long answers |
| **Semantic Cache** | Sub-millisecond cache hits eliminate 90%+ of repeated LLM calls |
| **Lazy Loading** | Heavy models (spaCy, cross-encoder) loaded on first use, not at startup |
| **gzip Compression** | Middleware compresses responses > 1KB |

---

## Future Enhancements

### Short-term (v1.1)
- [ ] Multi-user support with JWT authentication
- [ ] Conversation history / multi-turn chat
- [ ] Webhook notifications on ingestion completion
- [ ] Batch document upload (ZIP archives)

### Medium-term (v1.5)
- [ ] LangGraph-based agentic workflows
- [ ] Async ingestion queue (Celery / ARQ)
- [ ] Redis cache backend (horizontal scaling)
- [ ] Custom embedding model fine-tuning pipeline
- [ ] Document versioning and diff tracking

### Long-term (v2.0)
- [ ] Multi-tenant architecture
- [ ] Qdrant Cloud migration path
- [ ] RAG evaluation framework (RAGAS integration)
- [ ] A/B testing for retrieval strategies
- [ ] Kubernetes deployment with auto-scaling
- [ ] GraphRAG knowledge graph layer
