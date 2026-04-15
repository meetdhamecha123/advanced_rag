# Advanced RAG Frontend — React + MUI + TanStack Query

## Goal
Build a premium, production-grade React frontend for the existing Advanced RAG FastAPI backend. The UI must feel like a world-class AI product (think ChatGPT / Perplexity quality) while being memory-efficient, smooth, and architecturally sound.

---

## Technology Stack

| Layer | Choice | Why |
|---|---|---|
| **Framework** | React 19 + Vite | Fastest HMR, smallest bundle, tree-shaking |
| **UI Library** | MUI v6 (Material UI) | Production-proven, accessible, themeable, dark mode built-in |
| **Data Fetching** | TanStack Query v5 | Auto-caching, background refetch, optimistic updates, zero memory leaks via GC |
| **Routing** | React Router v7 | File-based layouts, lazy loading per route |
| **State** | Zustand (lightweight) | Only for UI state (sidebar open, theme). Server state lives in TanStack Query |
| **Streaming** | Native `EventSource` / `fetch` + ReadableStream | For SSE chat streaming from `/api/v1/query/stream` |
| **Forms** | React Hook Form + Zod | Zero re-renders, schema validation |
| **Icons** | MUI Icons + Lucide React | Consistent iconography |
| **Animations** | Framer Motion | Smooth page transitions, message animations |
| **HTTP Client** | Axios (with interceptor) | Request/response interceptors, error normalization |
| **Notifications** | Notistack (MUI snackbar) | Toast notifications for upload status, errors |
| **Markdown** | react-markdown + rehype-highlight | Render LLM markdown answers with syntax highlighting |

---

## Architecture Principles

### 1. Server State vs UI State Separation
- **TanStack Query** owns ALL server data (documents, queries, chat sessions, health). No Redux. No `useState` for API data.
- **Zustand** owns ONLY ephemeral UI state (sidebar toggle, modal open, theme preference).
- This eliminates stale data bugs and memory leaks completely.

### 2. Code Splitting & Lazy Loading
Every route is lazy-loaded via `React.lazy()` so the initial bundle only loads the shell + current page. Heavy pages (Document Preview, Chat) load on demand.

### 3. Optimistic Updates
When uploading a document, the UI immediately shows it in the list with `status: "pending"` before the server confirms. TanStack Query's `onMutate` handles this.

### 4. Background Polling
Document processing status (`pending → processing → indexed`) is tracked via TanStack Query's `refetchInterval`. Polling stops automatically when the document reaches a terminal state (`indexed` or `failed`).

### 5. SSE Streaming for Chat
Chat responses stream token-by-token using the `/api/v1/query/stream` SSE endpoint. A custom `useStreamingChat` hook manages the EventSource lifecycle, buffer, and cleanup.

---

## Backend API Surface (What We're Building Against)

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/v1/health/` | GET | Liveness probe |
| `/api/v1/health/ready` | GET | Readiness probe (Qdrant + SQLite + Gemini) |
| `/api/v1/documents/` | POST | Upload document (multipart/form-data) |
| `/api/v1/documents/` | GET | List documents (paginated, filterable by status) |
| `/api/v1/documents/{id}` | GET | Get document metadata + processing status |
| `/api/v1/documents/{id}` | DELETE | Delete document from all stores |
| `/api/v1/documents/{id}/download` | GET | Download original file |
| `/api/v1/documents/{id}/preview` | GET | Preview extracted text |
| `/api/v1/documents/{id}/retry` | POST | Retry failed ingestion |
| `/api/v1/documents/status?name=X` | GET | Check status by name |
| `/api/v1/documents/all/purge?confirm=true` | DELETE | Full system reset |
| `/api/v1/query/` | POST | RAG query (JSON or SSE streaming) |
| `/api/v1/query/stream` | POST | Dedicated SSE streaming endpoint |
| `/api/v1/chat/sessions` | POST | Create chat session |
| `/api/v1/chat/sessions` | GET | List chat sessions |
| `/api/v1/chat/sessions/{id}` | GET | Get chat history |
| `/api/v1/chat/sessions/{id}` | DELETE | Delete session |
| `/api/v1/chat/sessions/{id}/messages` | POST | Send chat message (multi-turn) |
| `/api/v1/cache/stats` | GET | Cache statistics |
| `/api/v1/cache/flush` | DELETE | Flush cache |
| `/api/v1/cache/invalidate/{doc_id}` | DELETE | Invalidate document cache |

---

## Page & Component Layout

### Pages (5 main routes)

#### 1. `/` — Dashboard
- System health status card (green/yellow/red indicators)
- Quick stats: total documents, total chunks, cache hit rate
- Recent documents list (last 5)
- Quick upload dropzone
- Backend version & environment indicator

#### 2. `/documents` — Document Manager
- Drag & drop upload zone with progress bar
- Document table with columns: Name, Type (icon), Size, Status (chip), Pages, Chunks, Created
- Status filter tabs: All | Pending | Processing | Indexed | Failed
- Row actions: Preview, Download, Retry (if failed), Delete
- Inline live progress bar for `processing` documents (chunks_completed / total_chunks)
- Pagination controls
- Bulk actions: Delete selected, Purge all (with confirmation dialog)

#### 3. `/chat` — AI Chat Interface (Primary Page)
- Sidebar: List of chat sessions (create new, delete, rename)
- Main area: Message thread with markdown rendering
- Input bar: Text input + document selector dropdown + send button
- Streaming: Tokens appear character-by-character
- Citations: Clickable source cards below each AI message showing document name, page number, relevance score, and text snippet
- Performance: Show retrieval time, generation time, cache hit badge
- Empty state: Illustration + "Upload a document and ask a question"

#### 4. `/documents/{id}` — Document Detail / Preview
- Document metadata card (name, type, size, author, pages, timestamps)
- Tab view: Extracted Text (paginated) | Chunk Viewer | Raw Metadata
- Re-index / Retry button
- Delete button with confirmation

#### 5. `/settings` — System Settings
- Cache statistics card (entries, size, hit rate)
- Flush cache button
- System health detailed view
- API info (version, environment)

---

## File Structure

```
frontend/
├── index.html
├── vite.config.ts
├── tsconfig.json
├── package.json
├── .env
├── .env.example
│
├── public/
│   └── favicon.svg
│
└── src/
    ├── main.tsx                          # Entry point
    ├── App.tsx                           # Router + providers
    │
    ├── api/                             # HTTP layer
    │   ├── client.ts                    # Axios instance + interceptors
    │   ├── documents.ts                 # Document API functions
    │   ├── query.ts                     # Query/streaming API functions
    │   ├── chat.ts                      # Chat session/message API
    │   ├── cache.ts                     # Cache admin API
    │   └── health.ts                    # Health check API
    │
    ├── hooks/                           # TanStack Query hooks
    │   ├── useDocuments.ts              # useDocumentList, useUploadDocument, useDeleteDocument
    │   ├── useDocumentStatus.ts         # Polling hook for processing status
    │   ├── useQuery.ts                  # useRAGQuery (single-turn)
    │   ├── useStreamingChat.ts          # SSE streaming hook
    │   ├── useChatSessions.ts           # Session CRUD hooks
    │   ├── useChatHistory.ts            # Message history hook
    │   ├── useHealth.ts                 # System health hook
    │   └── useCache.ts                  # Cache stats/flush hooks
    │
    ├── stores/                          # Zustand (UI state only)
    │   ├── useThemeStore.ts             # Dark/light mode
    │   └── useUIStore.ts                # Sidebar open, active chat ID
    │
    ├── pages/                           # Route components (lazy loaded)
    │   ├── Dashboard.tsx
    │   ├── Documents.tsx
    │   ├── DocumentDetail.tsx
    │   ├── Chat.tsx
    │   └── Settings.tsx
    │
    ├── components/                      # Shared/reusable components
    │   ├── layout/
    │   │   ├── AppShell.tsx             # Sidebar + top bar + main content
    │   │   ├── Sidebar.tsx              # Navigation sidebar
    │   │   └── TopBar.tsx               # Header bar with breadcrumbs
    │   │
    │   ├── documents/
    │   │   ├── UploadDropzone.tsx        # Drag & drop upload area
    │   │   ├── DocumentTable.tsx         # Full document table
    │   │   ├── DocumentRow.tsx           # Single row in table
    │   │   ├── StatusChip.tsx            # Colored status badge
    │   │   ├── ProcessingProgress.tsx    # Live ingestion progress bar
    │   │   └── DocumentPreview.tsx       # Extracted text viewer
    │   │
    │   ├── chat/
    │   │   ├── ChatSidebar.tsx           # Session list
    │   │   ├── MessageThread.tsx         # Scrollable message list
    │   │   ├── MessageBubble.tsx         # Single message (user/assistant)
    │   │   ├── StreamingMessage.tsx      # Animated streaming text
    │   │   ├── CitationCard.tsx          # Source attribution card
    │   │   ├── ChatInput.tsx             # Input bar with doc selector
    │   │   └── EmptyChat.tsx             # Empty state illustration
    │   │
    │   ├── dashboard/
    │   │   ├── HealthCard.tsx            # System health indicator
    │   │   ├── StatsCard.tsx             # Metric card (docs, chunks, etc.)
    │   │   └── QuickUpload.tsx           # Mini upload zone
    │   │
    │   └── common/
    │       ├── ConfirmDialog.tsx         # Reusable confirmation modal
    │       ├── ErrorBoundary.tsx         # React error boundary
    │       ├── LoadingSkeleton.tsx       # Shimmer loading states
    │       ├── MarkdownRenderer.tsx      # LLM answer renderer
    │       └── PageHeader.tsx            # Page title + actions
    │
    ├── theme/
    │   ├── theme.ts                     # MUI theme config (dark + light)
    │   ├── palette.ts                   # Color palette
    │   └── typography.ts                # Font config (Inter)
    │
    ├── types/                           # TypeScript types (mirror backend schemas)
    │   ├── document.ts
    │   ├── query.ts
    │   ├── chat.ts
    │   ├── cache.ts
    │   └── health.ts
    │
    └── utils/
        ├── formatters.ts                # File size, date, duration formatters
        ├── constants.ts                 # API base URL, polling intervals
        └── mimeIcons.ts                 # MIME type → icon mapping
```

---

## Proposed Changes (Phase-by-Phase)

### Phase 1: Project Scaffold & Theme
> Vite + React + TypeScript + MUI + TanStack Query + Zustand + React Router

1. Initialize Vite project in `e:\Advanced_python_skills\advanced_rag\frontend\`
2. Install all dependencies
3. Configure MUI dark/light theme with premium palette (deep indigo/violet primary, dark background)
4. Set up `AppShell` layout with responsive sidebar navigation
5. Configure React Router with lazy-loaded routes
6. Set up TanStack QueryClient with sensible defaults (staleTime, gcTime, retry)
7. Set up Axios client with base URL from `.env` and error interceptor
8. Set up Notistack for toast notifications

**Deliverable:** Running app at `http://localhost:5173` with navigation shell, dark mode toggle, empty pages.

---

### Phase 2: Document Management
> Upload, list, status tracking, preview, delete

1. Build TypeScript types mirroring backend `DocumentMetadata`, `DocumentUploadResponse`
2. Build API layer (`api/documents.ts`) for all document endpoints
3. Build TanStack Query hooks:
   - `useDocuments(page, status)` — paginated list with status filter
   - `useDocument(id)` — single document metadata
   - `useUploadDocument()` — mutation with optimistic update
   - `useDeleteDocument()` — mutation with cache invalidation
   - `useDocumentStatus(id)` — polling hook (refetchInterval: 2s while processing)
4. Build `UploadDropzone` component (drag & drop, file type validation, progress)
5. Build `DocumentTable` with MUI DataGrid or custom table
6. Build `StatusChip` (pending=orange, processing=blue+pulse, indexed=green, failed=red)
7. Build `ProcessingProgress` (animated bar showing chunks_completed / total_chunks)
8. Build `DocumentDetail` page with text preview and chunk viewer

**Deliverable:** Full document CRUD with live processing status tracking.

---

### Phase 3: Chat Interface (Core Feature)
> Multi-turn chat with SSE streaming, citations, markdown rendering

1. Build chat TypeScript types
2. Build API layer (`api/chat.ts`, `api/query.ts`)
3. Build TanStack Query hooks for sessions CRUD
4. Build `useStreamingChat` custom hook:
   - Uses `fetch()` with `ReadableStream` for SSE
   - Accumulates tokens into a buffer
   - Exposes `{ messages, isStreaming, sendMessage, stopStreaming }`
   - Cleans up EventSource on unmount (no memory leaks)
5. Build `ChatSidebar` — session list with create/delete
6. Build `MessageThread` — virtualized scrollable message list (react-window to handle 100+ messages)
7. Build `MessageBubble` — user (right-aligned) vs assistant (left-aligned, with avatar)
8. Build `StreamingMessage` — animated cursor while tokens arrive
9. Build `CitationCard` — expandable source cards below AI messages
10. Build `ChatInput` — input bar with document scope dropdown, send button, keyboard shortcuts
11. Build `MarkdownRenderer` — renders LLM markdown with syntax highlighting, tables, lists
12. Build `EmptyChat` — welcoming empty state

**Deliverable:** Full ChatGPT-like interface with streaming, citations, multi-turn memory.

---

### Phase 4: Dashboard & Settings
> System overview, health monitoring, cache management

1. Build health API hooks
2. Build `Dashboard` page with:
   - Health status card (animated green/red pulse)
   - Stats cards (total docs, total chunks, cache entries)
   - Recent documents mini-list
   - Quick upload zone
3. Build `Settings` page with:
   - Cache stats display
   - Flush cache button (with confirmation)
   - System info (version, environment)

**Deliverable:** Operational dashboard and admin settings page.

---

### Phase 5: Polish & Production

1. Add `ErrorBoundary` to catch React crashes gracefully
2. Add loading skeletons for all data-fetching states
3. Add smooth page transitions with Framer Motion
4. Add keyboard shortcuts (Ctrl+K for search, Ctrl+N for new chat)
5. Add responsive design (mobile sidebar collapse)
6. Add PWA manifest for installability
7. Configure production build optimization (chunk splitting, compression)
8. Add Docker multi-stage build for frontend (`nginx` serving static files)
9. Update `docker-compose.yml` to include frontend service

**Deliverable:** Production-ready, polished frontend.

---

## Key Design Decisions

### Why TanStack Query over Redux/Context for server state?
- **Automatic garbage collection**: Unused query data is freed after `gcTime` (5 min default). No manual cleanup. No memory leaks.
- **Background refetching**: Stale data is refreshed automatically when the user returns to a tab.
- **Deduplication**: If 3 components request the same document list, only 1 HTTP call is made.
- **Optimistic updates**: Upload a doc → it appears instantly → server confirms later.

### Why Zustand over Redux for UI state?
- Only 2 stores (theme + UI). Redux is overkill.
- No boilerplate. No action creators. No reducers.
- 1KB bundle size vs Redux's 7KB.

### Why Axios over native fetch?
- Request/response interceptors for centralized error handling
- Automatic JSON serialization
- Request cancellation via AbortController
- Base URL + default headers configured once

### Why react-window for chat messages?
- Chat can have 100+ messages. Rendering all DOM nodes causes jank.
- react-window only renders visible messages (~10-15 at a time).
- Smooth scrolling even with 1000 messages.

---

## Verification Plan

### Automated Tests
- Run `npm run build` to verify zero TypeScript errors
- Run `npm run lint` to verify zero ESLint errors

### Manual / Browser Verification
1. Upload a PDF → verify status transitions: pending → processing → indexed
2. Upload an image → verify OCR processing
3. Ask a question about the uploaded document → verify streaming response with citations
4. Verify multi-turn chat ("What is X?" → "Tell me more about it" → context resolves)
5. Delete a document → verify it disappears from list and chat doc selector
6. Toggle dark/light mode → verify all components theme correctly
7. Resize to mobile width → verify responsive sidebar collapse
8. Check DevTools Memory tab → verify no memory leaks after navigating between pages

---

## Open Questions

> [!IMPORTANT]
> **Frontend location**: Should the frontend live inside `e:\Advanced_python_skills\advanced_rag\frontend\` (monorepo) or in a separate top-level directory like `e:\Advanced_python_skills\rag_frontend\`?

> [!IMPORTANT]
> **Docker deployment**: Should the frontend be:
> - **(A)** A separate Docker container (nginx serving static files) added to `docker-compose.yml`?
> - **(B)** Built and served by the FastAPI backend (via `StaticFiles` mount)?
> Option A is standard production practice. Option B is simpler for a single-developer setup.

> [!IMPORTANT]
> **Authentication**: Your backend currently has no auth. Should we add a simple login screen, or is this an internal tool where auth isn't needed?
