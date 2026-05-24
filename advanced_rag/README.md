<![CDATA[<div align="center">

# 🧠 Advanced RAG System

**A production-grade Retrieval-Augmented Generation platform with multi-agent orchestration, Google Workspace & Slack integrations, and natural language database querying.**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![React 18](https://img.shields.io/badge/React-18+-61DAFB?logo=react&logoColor=black)](https://react.dev)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://docs.docker.com/compose/)
[![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph-FF6F00)](https://langchain-ai.github.io/langgraph/)
[![Qdrant](https://img.shields.io/badge/Qdrant-Vector_DB-DC382D)](https://qdrant.tech)

---

*Upload documents. Ask questions. Connect Gmail, Drive, Docs, Sheets, Slack. Query databases in plain English. All from one unified AI assistant.*

</div>

---

## 📋 Table of Contents

- [Overview](#-overview)
- [Key Features](#-key-features)
- [Architecture](#-architecture)
- [Tech Stack](#-tech-stack)
- [Project Structure](#-project-structure)
- [Getting Started](#-getting-started)
- [Environment Variables](#-environment-variables)
- [API Reference](#-api-reference)
- [Frontend](#-frontend)
- [MCP Tool System](#-mcp-tool-system)
- [LLM Gateway](#-llm-gateway)
- [Agentic Strategies](#-agentic-strategies)
- [Roadmap](#-roadmap)

---

## 🔭 Overview

Advanced RAG is a **full-stack AI application** that goes far beyond simple question-answering. It combines:

- **Document Intelligence** — Upload PDFs, DOCX, Excel, images (with OCR) and query them using hybrid vector search with reranking
- **Multi-Agent Orchestration** — A LangGraph-based pipeline with specialized agents for routing, reasoning, decomposition, retrieval, synthesis, and validation
- **Google Workspace Integration** — Connect Gmail, Google Drive, Docs, and Sheets via OAuth2. Read emails, search files, create documents — all through natural language
- **Slack Integration** — Read channels, search messages, send messages, and upload files to Slack workspaces
- **Natural Language Database Queries** — Connect SQLite/CSV/Excel databases and query them in plain English (NL-to-SQL)
- **MCP Action Orchestration** — A Model Context Protocol engine with human-in-the-loop confirmation gates for destructive actions
- **Multi-Provider LLM Gateway** — Automatic key rotation, circuit breakers, and failover across Gemini, Groq, OpenRouter, and NVIDIA

---

## ✨ Key Features

### 📄 Document Processing & RAG
| Feature | Description |
|---------|-------------|
| **Multi-format ingestion** | PDF, DOCX, Excel (.xlsx/.xls), TXT, images (PNG, JPG, TIFF) |
| **OCR support** | Tesseract-based OCR with auto-language detection (English, Hindi, Gujarati, and more) |
| **Hybrid retrieval** | Dense vectors (BGE-M3) + BM25 sparse search with configurable weights |
| **Cross-encoder reranking** | MiniLM reranker for precision boosting |
| **Semantic caching (CAG)** | Cosine-similarity cache with configurable threshold — instant cache hits |
| **Page-level indexing** | Track which page each chunk came from for citation |

### 🤖 Multi-Agent Intelligence
| Agent | Role |
|-------|------|
| **Intent Parser** | Detects multi-task queries and decomposes them into a DAG |
| **Router Agent** | Classifies query type (factual, analytical, conversational, database, integration) |
| **Reasoning Agent** | Plans retrieval strategy before searching |
| **Decomposition Agent** | Breaks complex questions into sub-queries |
| **Retrieval Agent** | Executes hybrid search with adaptive strategies |
| **Synthesis Agent** | Generates final answers with citations |
| **Validator Agent** | Checks for hallucinations and factual accuracy |

### 🔗 Integrations (41 Actions)
| Provider | Read Actions | Write Actions |
|----------|-------------|---------------|
| **Gmail** | Search, get email, get thread, list labels | Send, draft, reply, forward |
| **Google Drive** | List files, search, get metadata, download | Create folder, share, delete, copy |
| **Google Docs** | Get document, get metadata | Create, insert text, replace text, append |
| **Google Sheets** | Get spreadsheet, read range, search values | Create, write range, append rows, clear |
| **Slack** | List channels, history, threads, search, users | Send message, reply, react, upload, edit, delete |

### 🗄️ Database Communicator
- **Connect** SQLite databases, CSV files, or Excel files
- **Query** in natural language — AI generates and executes SQL
- **Explore** schemas, tables, and columns interactively
- **Safety** — Read-only connections with query validation

### 🛡️ Safety & Confirmation Gates
Every integration action is classified by safety level:
- 🟢 **Read-Only** — Auto-execute (search emails, list files)
- 🟡 **Write-Safe** — Auto-execute (create draft, add reaction)
- 🔴 **Write-Destructive** — Requires user confirmation (send email, share file)
- ⛔ **Irreversible** — Requires user confirmation (delete file, delete message)

---

## 🏗 Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│                        React Frontend                            │
│  Dashboard │ Documents │ Workspace │ Database │ Integrations     │
└──────────────────────────┬───────────────────────────────────────┘
                           │ REST API
┌──────────────────────────▼───────────────────────────────────────┐
│                      FastAPI Backend                              │
│                                                                   │
│  ┌─────────────┐  ┌──────────────┐  ┌─────────────────────────┐ │
│  │  LLM Gateway │  │  RAG Graph   │  │   MCP Orchestrator      │ │
│  │  (4 providers│  │  (LangGraph) │  │   (41 actions)          │ │
│  │  22 API keys)│  │              │  │                         │ │
│  └──────┬──────┘  └──────┬───────┘  └────────┬────────────────┘ │
│         │                │                    │                   │
│  ┌──────▼──────┐  ┌──────▼───────┐  ┌────────▼────────────────┐ │
│  │ Key Pool    │  │ 7 Agents     │  │  OAuth2 Token Store     │ │
│  │ Circuit     │  │ 7 Strategies │  │  Fernet Encryption      │ │
│  │ Breaker     │  │ Intent DAG   │  │  Confirmation Gate      │ │
│  └─────────────┘  └──────┬───────┘  └─────────────────────────┘ │
│                          │                                       │
│  ┌───────────────────────▼──────────────────────────────────────┐│
│  │                   Data Layer                                  ││
│  │  Qdrant (vectors) │ SQLite (metadata) │ DiskCache (semantic) ││
│  └───────────────────────────────────────────────────────────────┘│
└──────────────────────────────────────────────────────────────────┘
```

---

## 🛠 Tech Stack

### Backend
| Technology | Purpose |
|------------|---------|
| **FastAPI** | Async REST API framework |
| **LangGraph** | Multi-agent StateGraph orchestration |
| **Qdrant** | Vector database (dense + sparse hybrid search) |
| **SQLite + SQLAlchemy** | Metadata, chat history, OAuth tokens, audit logs |
| **Sentence Transformers** | BGE-M3 multilingual embeddings (1024-dim) |
| **DuckDB** | In-process SQL engine for CSV/Excel/SQLite querying |
| **Tesseract OCR** | Multi-language document OCR |
| **Fernet (cryptography)** | OAuth token encryption at rest |
| **httpx** | Async HTTP client for all external APIs |

### Frontend
| Technology | Purpose |
|------------|---------|
| **React 18** | UI framework with TypeScript |
| **Vite** | Build tooling and dev server |
| **Zustand** | Lightweight state management |
| **React Router** | Client-side routing |
| **Lucide React** | Icon library |

### Infrastructure
| Technology | Purpose |
|------------|---------|
| **Docker Compose** | Multi-container orchestration (API + Qdrant) |
| **Alembic** | Database schema migrations |

---

## 📁 Project Structure

```
advanced_rag/
├── app/
│   ├── main.py                     # FastAPI app factory + lifespan
│   ├── agents/                     # Multi-agent system
│   │   ├── intent_parser.py        # Multi-task DAG decomposition
│   │   ├── router_agent.py         # Query type classification
│   │   ├── reasoning_agent.py      # Retrieval strategy planning
│   │   ├── decomposition_agent.py  # Sub-query generation
│   │   ├── retrieval_agent.py      # Hybrid vector search
│   │   ├── synthesis_agent.py      # Answer generation + citations
│   │   ├── validator_agent.py      # Hallucination detection
│   │   ├── strategies/             # 7 advanced reasoning strategies
│   │   │   ├── adaptive_retrieval.py
│   │   │   ├── confidence_escalation.py
│   │   │   ├── few_shot_memory.py
│   │   │   ├── hierarchical_summary.py
│   │   │   ├── knowledge_graph.py
│   │   │   ├── moa.py             # Mixture-of-Agents
│   │   │   └── self_reflection.py
│   │   └── tools/                  # Agent tool implementations
│   ├── api/v1/
│   │   ├── router.py               # API route registration
│   │   └── endpoints/
│   │       ├── integrations.py     # OAuth2 connect/callback/disconnect
│   │       ├── mcp.py             # MCP action listing + workflow execution
│   │       └── database.py        # Database connect/query/schema
│   ├── cache/
│   │   └── semantic_cache.py       # Cosine-similarity CAG cache
│   ├── config/
│   │   └── settings.py             # Pydantic BaseSettings (all config)
│   ├── database_comm/              # NL-to-SQL database communicator
│   │   ├── db_agent.py            # Natural language query engine
│   │   ├── intent_detector.py     # Query vs. schema exploration
│   │   ├── connection_manager.py  # Multi-connection pool
│   │   ├── security.py            # SQL injection prevention
│   │   └── connectors/
│   │       ├── base_connector.py  # Abstract connector interface
│   │       └── sqlite_connector.py # DuckDB-backed SQLite connector
│   ├── db/
│   │   ├── database.py            # Async SQLAlchemy engine
│   │   └── models.py             # ORM models (documents, chats, tokens, executions)
│   ├── graph/
│   │   └── rag_graph.py           # LangGraph StateGraph definition
│   ├── integrations/
│   │   ├── mcp/                   # Model Context Protocol engine
│   │   │   ├── orchestrator.py    # Multi-step workflow executor
│   │   │   ├── action_classifier.py # Safety level classification
│   │   │   ├── confirmation_gate.py # Human-in-the-loop pause/resume
│   │   │   └── execution_store.py # Workflow state persistence
│   │   ├── oauth/                 # OAuth2 infrastructure
│   │   │   ├── google_oauth.py    # Google consent flow + token exchange
│   │   │   ├── slack_oauth.py     # Slack OAuth2 flow
│   │   │   ├── token_store.py     # Fernet-encrypted token persistence
│   │   │   ├── token_refresher.py # Automatic token refresh
│   │   │   └── scopes.py         # Google + Slack scope definitions
│   │   └── providers/             # API clients for each service
│   │       ├── base.py           # Abstract MCPProvider interface
│   │       ├── gmail/            # Gmail API (client.py + tools.py)
│   │       ├── drive/            # Drive API (client.py + tools.py)
│   │       ├── docs/             # Docs API (client.py + tools.py)
│   │       ├── sheets/           # Sheets API (client.py + tools.py)
│   │       └── slack/            # Slack Web API (client.py + tools.py)
│   ├── llm/
│   │   ├── gateway.py             # Multi-provider LLM gateway
│   │   ├── key_pool.py           # Round-robin API key rotation
│   │   ├── circuit_breaker.py    # Per-key failure circuit breakers
│   │   ├── metrics.py            # Request/latency/error tracking
│   │   ├── task_router.py        # Route queries to optimal model
│   │   └── streaming_handler.py  # SSE streaming support
│   ├── loaders/                   # Document processors
│   │   ├── pdf_loader.py         # PyMuPDF + OCR fallback
│   │   ├── docx_loader.py        # python-docx
│   │   ├── excel_loader.py       # openpyxl + DuckDB
│   │   ├── image_loader.py       # Tesseract OCR
│   │   └── txt_loader.py         # Plain text
│   ├── services/
│   │   ├── document_service.py    # Upload, process, index pipeline
│   │   └── query_service.py      # Query orchestration entry point
│   ├── tools/
│   │   └── tool_manifest.json     # 14 registered tools with metadata
│   └── vectorstore/
│       └── qdrant_manager.py      # Qdrant client (create/upsert/search)
│
├── frontend/                      # React 18 + TypeScript + Vite
│   └── src/
│       ├── pages/
│       │   ├── Dashboard.tsx      # System overview + metrics
│       │   ├── Documents.tsx      # Upload & manage documents
│       │   ├── Workspace.tsx      # Multi-document RAG workspace
│       │   ├── Chat.tsx           # AI chat interface
│       │   ├── Database.tsx       # NL database querying
│       │   ├── Integrations.tsx   # OAuth connection management
│       │   ├── Monitoring.tsx     # LLM metrics + system health
│       │   ├── Settings.tsx       # Configuration panel
│       │   ├── Viewer.tsx         # Document viewer
│       │   └── DocumentDetail.tsx # Document detail page
│       ├── components/
│       │   ├── layout/            # Sidebar, ActivityBar, TopBar
│       │   ├── chat/              # Chat bubbles, input, streaming
│       │   ├── workspace/         # Multi-doc workspace components
│       │   ├── database/          # Database chat interface
│       │   └── viewer/            # PDF/document viewer
│       ├── api/                   # API client functions
│       ├── stores/                # Zustand state stores
│       └── theme/                 # Design tokens + theming
│
├── docker-compose.yml             # Production: API + Qdrant
├── docker-compose.dev.yml         # Development with hot reload
├── Dockerfile                     # Multi-stage build (builder → runtime)
├── requirements.txt               # Python dependencies
├── alembic/                       # Database migrations
└── .env.example                   # Environment variable template
```

---

## 🚀 Getting Started

### Prerequisites

- **Docker Desktop** — [Install](https://docs.docker.com/desktop/)
- **Node.js 18+** — [Install](https://nodejs.org/) (for frontend)
- **Google Cloud Console project** — For Gmail/Drive/Docs/Sheets OAuth (optional)
- **Slack App** — For Slack integration (optional)

### 1. Clone & Configure

```bash
git clone https://github.com/yourusername/advanced-rag.git
cd advanced-rag

# Copy environment template and fill in your API keys
cp .env.example .env
```

### 2. Set Required API Keys (in `.env`)

```env
# At minimum, you need ONE LLM provider:
GEMINI_API_KEY=your_gemini_key_here

# For Google Workspace integrations (optional):
GOOGLE_CLIENT_ID=your_google_oauth_client_id
GOOGLE_CLIENT_SECRET=your_google_oauth_client_secret
GOOGLE_REDIRECT_URI=http://localhost:8000/api/v1/integrations/google/callback

# For Slack integration (optional):
SLACK_CLIENT_ID=your_slack_app_client_id
SLACK_CLIENT_SECRET=your_slack_app_client_secret
SLACK_REDIRECT_URI=http://localhost:8000/api/v1/integrations/slack/callback

# Encryption key for OAuth tokens (generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
OAUTH_ENCRYPTION_KEY=your_fernet_key_here
```

### 3. Start Backend (Docker)

```bash
# Build image + start API + Qdrant
docker compose up -d --build

# Watch logs until "Application startup complete"
docker compose logs -f rag-api
```

The API will be available at **http://localhost:8000**

### 4. Start Frontend

```bash
cd frontend
npm install
npm run dev
```

The UI will be available at **http://localhost:5173**

### 5. Verify

```bash
# Health check
curl http://localhost:8000/api/v1/health

# API docs
open http://localhost:8000/docs
```

---

## ⚙️ Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `GEMINI_API_KEY` | ✅ | — | Google Gemini API key |
| `GEMINI_MODEL` | ❌ | `gemini-2.5-flash` | LLM model name |
| `EMBEDDING_MODEL` | ❌ | `BAAI/bge-m3` | Embedding model (1024-dim) |
| `QDRANT_HOST` | ❌ | `localhost` | Qdrant server host |
| `QDRANT_PORT` | ❌ | `6333` | Qdrant server port |
| `CHUNK_SIZE` | ❌ | `512` | Document chunk size |
| `CHUNK_OVERLAP` | ❌ | `50` | Chunk overlap tokens |
| `RETRIEVAL_TOP_K` | ❌ | `20` | Number of chunks to retrieve |
| `CACHE_ENABLED` | ❌ | `true` | Enable semantic cache |
| `CACHE_SIMILARITY_THRESHOLD` | ❌ | `0.92` | Cache hit threshold |
| `OCR_LANGUAGES` | ❌ | `auto` | Tesseract OCR languages |
| `GOOGLE_CLIENT_ID` | ❌ | — | Google OAuth client ID |
| `GOOGLE_CLIENT_SECRET` | ❌ | — | Google OAuth client secret |
| `SLACK_CLIENT_ID` | ❌ | — | Slack app client ID |
| `SLACK_CLIENT_SECRET` | ❌ | — | Slack app client secret |
| `OAUTH_ENCRYPTION_KEY` | ❌ | — | Fernet key for token encryption |
| `RAG_API_KEY` | ❌ | — | API key auth (empty = disabled) |
| `LOG_LEVEL` | ❌ | `INFO` | Logging level |

---

## 📡 API Reference

### Document Management
| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/v1/documents/upload` | Upload and process a document |
| `GET` | `/api/v1/documents` | List all documents |
| `GET` | `/api/v1/documents/{id}` | Get document details |
| `DELETE` | `/api/v1/documents/{id}` | Delete a document |

### Query & Chat
| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/v1/query` | Ask a question (RAG pipeline) |
| `POST` | `/api/v1/query/stream` | Ask with SSE streaming response |
| `POST` | `/api/v1/workspace/query` | Multi-document workspace query |

### Database Communicator
| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/v1/database/connect` | Connect a SQLite/CSV/Excel database |
| `POST` | `/api/v1/database/query` | Natural language database query |
| `GET` | `/api/v1/database/schema` | Get connected database schema |
| `DELETE` | `/api/v1/database/disconnect` | Disconnect database |

### OAuth & Integrations
| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/v1/integrations/google/connect` | Start Google OAuth flow |
| `GET` | `/api/v1/integrations/google/callback` | Google OAuth callback |
| `GET` | `/api/v1/integrations/slack/connect` | Start Slack OAuth flow |
| `GET` | `/api/v1/integrations/slack/callback` | Slack OAuth callback |
| `GET` | `/api/v1/integrations/connections` | List active connections |
| `DELETE` | `/api/v1/integrations/{provider}/disconnect` | Revoke connection |

### MCP Actions
| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/v1/mcp/actions` | List all 41 available actions |
| `POST` | `/api/v1/mcp/execute` | Execute a multi-step workflow |
| `POST` | `/api/v1/mcp/confirm/{id}` | Confirm a destructive action |
| `POST` | `/api/v1/mcp/reject/{id}` | Reject a destructive action |
| `GET` | `/api/v1/mcp/pending` | List pending confirmations |

### System
| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/v1/health` | Health check |
| `GET` | `/api/v1/health/ready` | Readiness probe |
| `GET` | `/api/v1/metrics` | LLM gateway metrics |

---

## 🖥 Frontend

The frontend is a **React 18 + TypeScript** application with 10 pages:

| Page | Description |
|------|-------------|
| **Dashboard** | System overview — documents, queries, cache hits, LLM metrics |
| **Documents** | Upload, view, search, and manage documents |
| **Document Detail** | Inspect chunks, metadata, and page-level indexing |
| **Workspace** | Multi-document RAG workspace for cross-document analysis |
| **Chat** | AI chat interface with streaming responses |
| **Database** | Connect databases and query in natural language |
| **Integrations** | Connect/disconnect Google & Slack accounts via OAuth |
| **Monitoring** | LLM provider health, latency charts, error rates |
| **Settings** | Application configuration panel |
| **Viewer** | Full document viewer with page navigation |

---

## 🔧 MCP Tool System

The **Model Context Protocol (MCP)** system provides a unified interface for all integrations. Each action is registered in `tool_manifest.json` with:

- **Tool ID** — Unique identifier
- **Safety level** — Read-only, write-safe, write-destructive, or irreversible
- **Timeout** — Per-action timeout in milliseconds
- **Auth requirement** — Whether OAuth token is needed

### Workflow Execution Example

```json
POST /api/v1/mcp/execute
{
  "steps": [
    {"provider": "gmail", "action": "search_emails", "params": {"query": "from:boss subject:urgent"}},
    {"provider": "slack", "action": "send_message", "params": {"channel": "C123", "text": "Boss sent urgent email!"}}
  ],
  "user_id": "user@example.com"
}
```

The orchestrator will:
1. ✅ Auto-execute `search_emails` (read-only)
2. ⏸️ Pause and request confirmation for `send_message` (write-destructive)
3. ✅ Execute after user confirms via `/mcp/confirm/{id}`

---

## 🌐 LLM Gateway

The LLM Gateway manages **22 API keys across 4 providers** with enterprise-grade reliability:

| Provider | Model | Purpose |
|----------|-------|---------|
| **Gemini** | gemini-2.5-flash | Primary LLM (7 rotating keys) |
| **Groq** | llama-3.1-8b-instant | Fast fallback (7 keys) |
| **OpenRouter** | gemma-3-12b-it:free | Free tier fallback (7 keys) |
| **NVIDIA** | deepseek-r1 | Deep reasoning (1 key) |

**Features:**
- 🔄 **Round-robin key rotation** — Distributes load across all keys
- ⚡ **Circuit breakers** — Per-key failure isolation (auto-recovery)
- 📊 **Metrics** — Request count, latency, error rate per provider
- 🔀 **Task routing** — Routes queries to optimal model by complexity

---

## 🧪 Agentic Strategies

The system includes **7 advanced reasoning strategies** that agents can invoke:

| Strategy | Description |
|----------|-------------|
| **Adaptive Retrieval** | Dynamically adjusts search parameters based on query type |
| **Confidence Escalation** | Escalates to stronger models when confidence is low |
| **Few-Shot Memory** | Uses past successful Q&A pairs for in-context learning |
| **Hierarchical Summary** | Multi-level summarization for long documents |
| **Knowledge Graph** | Builds entity-relationship graphs from retrieved chunks |
| **Mixture of Agents (MoA)** | Aggregates responses from multiple LLM providers |
| **Self-Reflection** | Agent critiques and refines its own answers |

---

## 🗺 Roadmap

- [x] **Phase 1** — Core RAG pipeline (upload, chunk, embed, retrieve, synthesize)
- [x] **Phase 2** — Multi-agent LangGraph orchestration + intent parsing
- [x] **Phase 3** — Gmail & Google Drive integration
- [x] **Phase 4** — Google Docs, Sheets, full Workspace integration
- [x] **Phase 5** — Slack integration
- [ ] **Phase 6** — Enterprise hardening (rate limiting, RBAC, webhook events)
- [ ] **Phase 7** — Calendar, Microsoft 365, and Notion integrations
- [ ] **Phase 8** — Voice interface and mobile app

---

## 📄 License

This project is licensed under the MIT License.

---

<div align="center">

**Built with ❤️ using FastAPI, LangGraph, React, and Qdrant**

</div>
]]>
