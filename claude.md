Build a production-grade Retrieval-Augmented Generation (RAG) system with the following requirements:

## Core Requirements

### 1. Multi-Document Selective Chat

* Users can upload multiple documents (PDF, DOCX, TXT, etc.)
* Each document must be indexed independently with a unique `document_id`
* In the chat UI:

  * Users can select/deselect documents via checkboxes
  * Only selected documents should be used for retrieval during query time
* Retrieval must be filtered dynamically using selected document IDs
* Do NOT retrieve from unselected documents

### 2. RAG Architecture

* Use embedding-based vector search (e.g., Qdrant / PGVector / Chroma)
* Store metadata:

  * `document_id`
  * `user_id`
  * `chunk_id`
* Implement:

  * chunking strategy (semantic or sliding window)
  * embedding pipeline
  * top-k retrieval with filtering
* Response generation via LLM (support multiple providers with abstraction layer)

### 3. Asynchronous Document Processing

* Document ingestion must be async and non-blocking
* Use a background worker (Celery / FastAPI BackgroundTasks / Kafka consumers)
* Pipeline:

  1. Upload document
  2. Store raw file
  3. Queue processing job
  4. Chunk → Embed → Store in vector DB

### 4. Real-Time Progress Tracking

* Implement WebSocket-based progress updates
* Track stages:

  * UPLOADED
  * PROCESSING
  * CHUNKING
  * EMBEDDING
  * INDEXED
* Frontend must display a live progress bar per document
* Progress updates should be pushed from backend via WebSockets (not polling)

### 5. Document Visibility Logic

* Documents should NOT appear in "ready for chat" list until fully indexed
* Maintain document states:

  * `processing`
  * `ready`
  * `failed`
* Only `ready` documents are selectable for chat

### 6. Chat System

* Maintain chat sessions
* Each chat request must include:

  * `session_id`
  * selected `document_ids`
* Backend flow:

  1. Receive query
  2. Filter vector search using selected documents
  3. Retrieve top-k chunks
  4. Construct context
  5. Send to LLM
  6. Return response

### 7. Backend Stack

* FastAPI (async-first design)
* WebSockets for real-time updates
* Celery / Redis / Kafka for background jobs
* Vector DB (Qdrant preferred)
* PostgreSQL for metadata

### 8. Frontend Requirements

* React / Next.js
* Features:

  * Document upload UI
  * Checkbox selection for documents
  * Live progress bar via WebSocket
  * Chat interface with streaming responses
* State management:

  * React Query / Zustand

### 9. Performance & Scaling

* Batch embeddings
* Caching layer for embeddings and responses
* Support multi-tenant (user-level isolation)
* Horizontal scalability for workers

### 10. Bonus (Important)

* Implement streaming LLM responses (SSE or WebSockets)
* Add retry mechanism for failed processing
* Add rate limiting and logging

## Expected Output

* Clean modular architecture
* Folder structure
* Backend + frontend code
* WebSocket implementation
* Background worker setup
* Vector DB schema
* API contracts

Focus on production-grade design, scalability, and clean abstractions. Avoid toy examples.
