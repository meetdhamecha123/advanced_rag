# Advanced RAG System

> Production-grade Retrieval-Augmented Generation backend  
> Qdrant + CAG + PageIndex + Reasoning-First + Gemini + FastAPI

---

## Quick Start

```bash
# 1. Activate virtual environment
cd E:\Advanced_python_skills
.\venv\Scripts\activate

# 2. Install all dependencies
pip install -r requirements.txt

# 3. Configure environment
cd advanced_rag
copy .env.example .env
# Edit .env and set GEMINI_API_KEY

# 4. Run the server
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# 5. Open Swagger UI
# http://localhost:8000/docs
```

---

## Architecture

```
POST /api/v1/query
  → SemanticCache (CAG: cache hit? → return immediately)
  → ChainOfThought (reasoning trace)
  → QueryDecomposer (break complex queries)
  → [parallel via asyncio.gather]
      ├─ HybridRetriever (Qdrant dense + sparse RRF)
      └─ PageIndexRetriever (vectorless BM25)
  → Reranker (cross-encoder)
  → AnswerSynthesizer (Gemini grounded generation)
  → CitationBuilder (source attribution)
  → SemanticCache (store for future hits)
  ← RAGResponse { answer, citations[], metrics }
```

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/v1/documents/` | Upload a document |
| `GET` | `/api/v1/documents/` | List all documents |
| `GET` | `/api/v1/documents/{id}` | Get document by ID |
| `DELETE` | `/api/v1/documents/{id}` | Delete a document |
| `POST` | `/api/v1/query/` | RAG query (JSON response) |
| `POST` | `/api/v1/query/stream` | RAG query (SSE streaming) |
| `GET` | `/api/v1/cache/stats` | Cache statistics |
| `DELETE` | `/api/v1/cache/flush` | Flush cache |
| `DELETE` | `/api/v1/cache/invalidate/{id}` | Invalidate doc cache |
| `GET` | `/api/v1/health/` | Liveness probe |
| `GET` | `/api/v1/health/ready` | Readiness probe |

## Supported File Types

PDF, DOCX, XLSX, XLS, CSV, TXT, Markdown, PNG, JPEG, TIFF

## Project Structure

See [IMPLEMENTATION.md](IMPLEMENTATION.md) for full architecture details.
