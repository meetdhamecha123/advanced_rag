# Database Communication — Implementation Plan

**Reference project:** `Test_db_comm/` (a polished, single-file NL2SQL engine — "NexusDB Chat")
**Target project:** `app/database_comm/` + `app/api/v1/endpoints/database.py` + `frontend/src/components/database/`
**Goal:** Port the genuinely good capabilities from `Test_db_comm` into the production project **without losing any current functionality**, then add what's missing and remove dead/unwanted code.

> Date: 2026-06-21
> This document is the single source of truth for the port. Work top-to-bottom; each item is independently shippable.

---

## 1. Executive Summary

`Test_db_comm` is a feature-rich but **single-tenant, in-memory, SQLite-first prototype** built around a LangGraph `NL2SQLEngine` and a thin FastAPI app. It is *not* better architected than the target — the target is async, multi-connector, federated, multi-tenant-aware, and already integrated into a larger app. **But** `Test_db_comm` has ~12 user-facing features the target lacks.

The plan is therefore **not** "replace the target with the reference." It is: **lift the missing features into the target's existing abstractions** (`ConnectionManager`, `BaseConnector`, `DBAgent`, the SSE endpoints, the React components), keep them async and multi-connection, and persist their state in a proper metadata store.

### What the target ALREADY has (keep — do NOT regress)
- Async `DBAgent` pipeline: intent → schema → generate → validate → (confirm) → execute → format ([db_agent.py](app/database_comm/db_agent.py))
- Multi-connector architecture: SQLite, CSV/Excel/Parquet/JSON, MySQL ([connectors/](app/database_comm/connectors/))
- DuckDB **cross-database federation** (JOIN across MySQL + SQLite + CSV) ([federation.py](app/database_comm/federation.py)) — the reference has nothing like this
- Security layer: credential encryption, sanitizer, **safety analysis + risk levels**, autonomy modes ([security.py](app/database_comm/security.py))
- Intent detector (regex + LLM fallback) ([intent_detector.py](app/database_comm/intent_detector.py))
- Confirmation workflow with **typed confirmation** for destructive ops + resilient fallback when pending state is lost
- **Multi-step agentic reads** (chain queries until answered) — reference is single-shot
- Conversation memory, smalltalk/metadata short-circuits, general-vs-database scope routing
- SSE streaming endpoints + React UI (ConnectionDialog, ConnectionList, DatabaseChat, DataGrid, SchemaExplorer, QueryPanel)
- Saved connections persisted to `connections.json` with encryption

### What's MISSING (port from reference — the bulk of this plan)
| # | Feature | Reference source | Priority |
|---|---------|------------------|----------|
| F1 | **RAG schema linking** (top-K tables for large schemas) | `schema_linker.py`, `engine.schema_for_question` | **High** |
| F2 | **Persistent query history / audit log** | `history_store.py`, `/api/history` | **High** |
| F3 | **Export results to CSV / XLSX** | `app.py /api/export` | **High** |
| F4 | **Chart recommendation** (dynamic visualization spec) | `charts.py`, `_recommend_chart` | **High** |
| F5 | **Cross-table value locator** ("which table contains X") | `engine.locate_value`, `detect_locate_intent` | **High** |
| F6 | **Deterministic SQL classification** (sqlparse, reject MULTI) | `engine.classify_sql` | **High** |
| F7 | **Query suggestions / autocomplete** (schema-aware starters) | `engine.suggest_questions` | Medium |
| F8 | **Self-heal error feedback** (send real DB error back to LLM) | `engine._fix_sql` | Medium |
| F9 | **Rephrase / "retry with different phrasing"** | `engine.rephrase_question`, `/api/rephrase` | Medium |
| F10 | **Business glossary / semantic layer** | `format_glossary`, glossary tables | Medium |
| F11 | **Dashboard builder** (AI panels + pin + theme) | `generate_dashboard`, dashboard tables | Low |
| F12 | **Records relationship explorer** (FK-driven data tree) | `record_roots`, `record_children` | Low |
| F13 | **Schema browser w/ FK metadata** (structured) | `introspect_schema`, `/api/schema` | Medium |
| F14 | **PostgreSQL / MSSQL connectors** | `connection.py` dialect matrix | Low |

### What to REMOVE / clean up
- `app/database_comm/duckdb_federation.py` — **dead code** (not imported anywhere; superseded by `federation.py`). Delete it + stale `.pyc`.
- `Test_db_comm/` — delete the whole folder **after** the port is complete and verified (it is a vendored prototype, not part of the product). Until then keep for reference.
- `storage/db_connections/` test uploads, `storage/metadata.db-shm/-wal`, stray uploaded `.sqlite` files — gitignore + clean (see §6).
- Reconcile deleted `requirements-dev.txt` / `requirements.local.txt` (currently `D` in git status) — fold needed deps into `requirements.txt` (see §7).

### What NOT to port (intentionally drop)
- The reference's `NL2SQLEngine` LangGraph machinery, `engine.py`, `connection.py`, `mcp_server.py`, `app.py`, `static/` — the target already has equivalent or better orchestration. We port **features**, not the engine.
- Single-engine-per-session `engines{}` global, `:memory:` SQLite assumptions, the Fernet `.conn_key` file scheme (target already encrypts via `CredentialEncryptor`).
- Bedrock/DeepSeek-specific `<think>` stripping is already handled by the target's LLM gateway; reuse `extract_sql`-style cleanup only where needed (F6).

---

## 2. Architecture Decisions (read before coding)

1. **Persistence:** Introduce ONE metadata store module — `app/database_comm/metadata_store.py` — backed by the existing `storage/metadata.db` (SQLite). It owns: `query_log`, `glossary`, `dashboard_panels`, `dashboard_settings`. Mirror `history_store.py`'s API but make it **async-safe** (use `asyncio.to_thread` or `aiosqlite`) and **tenant-scoped by `connection_id` + `user_id`/`session_id`** (the reference keys only by `session_id`; the target is multi-tenant — always include the owning `connection_id`). Saved connections stay in `ConnectionManager` (`connections.json`) — do **not** duplicate them here.
2. **Keep everything async.** The reference is sync (`engine.invoke`, blocking SQLAlchemy). All ported logic must run through `await conn_manager.*` or `asyncio.to_thread`. No blocking calls in request handlers.
3. **Respect multi-connection / federation.** Reference assumes one DB. Every ported feature takes `connection_ids: list[str]` and works against the federated DuckDB session when >1 is selected (reuse `get_federation_specs` / `execute_federated_query`). Value-locator, suggestions, schema-linking all must handle the multi-schema case the target already builds in `analyze_schema`.
4. **Reuse the security layer.** All generated/auto-fixed/dashboard SQL must pass through `QuerySanitizer.sanitize(..., read_only=True)` for reads. The value locator builds parameterized SQL — keep it parameterized (the reference already does).
5. **LLM access** goes through `LLMGateway` + `TaskType` (never call Bedrock directly). Map reference's `self.llm.invoke` → `gateway.generate(..., task_type=...)`.
6. **No new global singletons in endpoints.** Follow the existing module-level `_conn_manager` pattern in [database.py](app/api/v1/endpoints/database.py); add a module-level `_metadata_store`.

---

## 3. Implementation Phases

### Phase 0 — Cleanup & scaffolding (do first)
- [ ] Delete `app/database_comm/duckdb_federation.py` and its `.pyc` files. Verify nothing imports it (`grep -rn duckdb_federation app/` returns only pyc).
- [ ] Add `app/database_comm/metadata_store.py` skeleton with `init_db()`, async wrappers, and the 4 tables (schema below). Call `init_db()` at app startup (where the app initializes other stores).
- [ ] Update `.gitignore` for `storage/metadata.db-shm`, `storage/metadata.db-wal`, `storage/db_connections/uploads/`.
- [ ] Add deps to `requirements.txt`: `sqlparse>=0.4`, `chromadb>=0.5` (optional, has lexical fallback), `aiosqlite>=0.19` (if chosen over `to_thread`). `openpyxl` is already present.

**`metadata_store.py` schema:**
```sql
CREATE TABLE IF NOT EXISTS query_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT, connection_id TEXT, user_id TEXT,
  question TEXT, sql TEXT, status TEXT,
  rows_returned INTEGER, result_rows TEXT,        -- JSON snapshot for export
  intent TEXT, operation TEXT, execution_time_ms REAL,
  timestamp TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_qlog_session ON query_log(session_id);
CREATE INDEX IF NOT EXISTS idx_qlog_conn ON query_log(connection_id);

CREATE TABLE IF NOT EXISTS glossary (
  connection_id TEXT, term TEXT, definition TEXT, created_at TEXT,
  PRIMARY KEY (connection_id, term)
);
CREATE TABLE IF NOT EXISTS dashboard_panels (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  connection_id TEXT, title TEXT, sql TEXT, chart_type TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS dashboard_settings (
  connection_id TEXT PRIMARY KEY, theme TEXT, updated_at TEXT
);
```

---

### Phase 1 — High-priority features

#### F6 — Deterministic SQL classification (security hardening) ⭐ do early
The target classifies *intent from the NL question*; it does **not** deterministically classify the *generated SQL*. The reference's `classify_sql` (sqlparse) is stricter — it rejects `MULTI` statements (a write smuggled behind a SELECT) and CTE-write detection.
- [ ] Add `classify_sql(sql) -> 'DQL'|'DML'|'DDL'|'DCL'|'TCL'|'MULTI'|'EMPTY'|'UNKNOWN'` to `security.py` (port `classify_sql` + `_first_keyword` from [engine.py:78](Test_db_comm/engine.py#L78)).
- [ ] In `QuerySanitizer.sanitize`, after the existing checks, call `classify_sql` and **reject `MULTI`/`UNKNOWN`/`EMPTY`** instead of relying solely on the `;` regex. Keep the existing DuckDB-danger blocks.
- [ ] In `validate_sql` ([db_agent.py:720](app/database_comm/db_agent.py#L720)), cross-check the deterministic SQL class against the detected intent — if intent said READ but `classify_sql` says DML/DDL, treat as a write (force confirmation). This closes the "LLM emitted a write for a read-classified question" hole.

#### F1 — RAG schema linking (large-schema accuracy) ⭐ highest value
Today `_build_schema_text` dumps **every** table into the prompt ([db_agent.py:180](app/database_comm/db_agent.py#L180)). On big DBs this blows the token budget and tanks accuracy.
- [ ] Port `schema_linker.py` → `app/database_comm/schema_linker.py` (ChromaDB with lexical fallback — already dependency-light and offline-safe). Keep `table_document`, `SchemaLinker.build/retrieve/_lexical`.
- [ ] In `db_agent.py`, add a `_schema_text_for_question(state, question)` that:
  - if total table count across all selected schemas ≤ threshold (15): return current full `_build_schema_text` (unchanged behavior),
  - else: build/cache a `SchemaLinker` over the combined tables, retrieve top-K (5), **expand by one FK hop** (port the logic from [engine.py:782](Test_db_comm/engine.py#L782)), and render only those tables. Preserve the `alias.table` qualification the target already does.
- [ ] Cache the linker per connection-set (invalidate on schema change / write). Wire it into `generate_sql`'s `schema_text = ...` line.
- [ ] **Multi-connection nuance:** the reference linker indexes one DB's tables; here, index the union across all `state.schemas`, tagging each table with its alias so retrieval still emits qualified names.

#### F2 — Persistent query history / audit log
- [ ] Implement `metadata_store.log_query(...)` (best-effort, never breaks the request — mirror [history_store.py:121](Test_db_comm/history_store.py#L121)) and `get_history(...)`, `get_query(...)`.
- [ ] In `DBAgent.run_stream` / `run`, log every terminal outcome (completed/error/cancelled) with `connection_id`, `session_id`, `intent`, `operation`, `execution_time_ms`, and a **JSON snapshot of result rows** (needed for export). Log multi-step reads as the final synthesized turn (+ optionally each step).
- [ ] New endpoint `GET /api/v1/db/history?connection_id=&limit=` → returns history rows.
- [ ] Frontend: add a **History panel** (clickable past queries re-run / copy). Add to `DatabaseChat` sidebar.

#### F3 — Export to CSV / XLSX
- [ ] Endpoint `GET /api/v1/db/export?query_id=&connection_id=&format=csv|xlsx` — port [app.py:687](Test_db_comm/app.py#L687) (CSV via `csv` streaming, XLSX via `openpyxl`). Read rows from `query_log.result_rows` snapshot (tenant-check `connection_id`).
- [ ] Reuse the endpoint's existing `_json_default` for cell coercion; add the reference's `_excel_cell` helper.
- [ ] Frontend: "Download CSV / Excel" buttons on each result block + in the History panel.

#### F4 — Chart recommendation
- [ ] Port `charts.py` → `app/database_comm/charts.py` (it MUST NEVER raise — keep the table fallback contract). Trim the exotic ECharts-GL/3D types to what the frontend actually renders (recommend: `bar, line, area, pie, doughnut, scatter, histogram, kpi, table`). Drop `globe/map3d/flowgl/...` unless the UI supports them.
- [ ] In `format_results` (read path), attach `state.results["chart"] = recommend_chart(question, sql, "DQL", rows_as_dicts)`. Note: target rows are **lists**, reference expects **list[dict]** — add a `columns+rows → list[dict]` adapter before calling.
- [ ] Stream the chart spec in the `results` SSE event and render it in the frontend (Chart.js). DataGrid already shows the table; add a chart toggle.

#### F5 — Cross-table value locator
"Which table contains 'INV-2024-001'?" — searches **data**, not schema. Scales via type-aware, index-friendly per-table scans.
- [ ] Add `locate_value(...)` as an async method (port [engine.py:1021](Test_db_comm/engine.py#L1021)) — but run it through the connectors:
  - For a single connection: introspect columns from the loaded schema, build the parameterized `SELECT ... WHERE col = :v OR ...` per table, run via `conn_manager.execute_query` (read-only). Keep type-awareness (skip BLOB/binary; numeric vs text columns), per-table LIMIT, global cap.
  - For federated: run against the federated DuckDB session.
- [ ] Add `detect_locate_intent(question)` (port [engine.py:196](Test_db_comm/engine.py#L196)) and route it in `DBAgent.run_stream` **before** NL2SQL (mirror [app.py:286](Test_db_comm/app.py#L286)): emit a `locate` SSE event with grouped hits.
- [ ] Endpoint `GET /api/v1/db/locate?connection_id=&value=&mode=exact|contains`.
- [ ] Frontend: a header "find value across tables" search box → renders grouped results.

---

### Phase 2 — Medium-priority features

#### F13 — Structured schema browser (FK metadata)
- [ ] The connectors return `ColumnInfo.foreign_key` already; ensure SQLite/MySQL connectors populate FKs (reference's `introspect_schema` builds `{ref_table, ref_column}`). Add FK extraction to connectors that lack it.
- [ ] Endpoint `GET /api/v1/db/connections/{id}/schema` already exists ([database.py:117](app/api/v1/endpoints/database.py#L117)) — extend it to include FK relationships so the `SchemaExplorer.tsx` can render a tree with FK links (port the structured shape from [engine.py:344](Test_db_comm/engine.py#L344)).

#### F8 — Self-heal with real DB error feedback
The target already retries on execution failure ([db_agent.py:_read_step](app/database_comm/db_agent.py#L937)) by stuffing `validation_error` back into the prompt. Improve it to match the reference's targeted `_fix_sql`:
- [ ] On execution error for a **read**, call a dedicated fix prompt that includes the *exact* DB error + failed SQL + schema (port [engine.py:897](Test_db_comm/engine.py#L897)), re-classify the fix with `classify_sql` (F6) so a "fix" can't smuggle a write, cap at 1 retry. Keep current behavior for writes (surface, don't auto-rerun a confirmed write).

#### F9 — Rephrase / retry-with-different-phrasing
- [ ] Add `rephrase_question(question, connection_ids)` to `DBAgent` (port [engine.py:957](Test_db_comm/engine.py#L957)) using `LLMGateway`.
- [ ] Endpoint `POST /api/v1/db/rephrase`.
- [ ] Frontend: on a failed/empty query, show a **"Retry with different phrasing"** button pre-filling the rewritten question (this is also listed in `Test_db_comm/CLAUDE.md` item 5).

#### F7 — Query suggestions / autocomplete
- [ ] Add `suggest_questions(connection_ids, n=8)` (port [engine.py:990](Test_db_comm/engine.py#L990)) — schema-aware starter questions, cached per connection-set, best-effort `[]` on error.
- [ ] Endpoint `GET /api/v1/db/suggestions?connection_id=`.
- [ ] Frontend: show starter chips when the chat is empty (also covers the reference's "Empty State" / "Query Suggestions" asks).

#### F10 — Business glossary / semantic layer
- [ ] `metadata_store` glossary CRUD (port [history_store.py:296](Test_db_comm/history_store.py#L296)).
- [ ] Port `format_glossary(glossary, question)` ([engine.py:497](Test_db_comm/engine.py#L497)) and inject matched terms into the `generate_sql` prompt.
- [ ] Endpoints: `GET/POST/DELETE /api/v1/db/glossary`.
- [ ] Frontend: a small glossary editor (term → SQL definition).

---

### Phase 3 — Low-priority / nice-to-have

#### F11 — Dashboard builder
- [ ] Port `generate_dashboard` ([engine.py:1115](Test_db_comm/engine.py#L1115)) + `run_readonly_sql` guard + panel persistence (`dashboard_panels`/`dashboard_settings`) + theme detection ([app.py:499](Test_db_comm/app.py#L499)).
- [ ] Endpoints: `/api/v1/db/dashboard`, `/dashboard/pin`, `/dashboard/panel`, `/dashboard/prompt`, `/dashboard/theme`.
- [ ] Frontend: a dashboard grid that pins charts from chat results. (Defer until F4 chart rendering is solid.)

#### F12 — Records relationship explorer
- [ ] Port `record_roots` / `record_children` ([engine.py:820](Test_db_comm/engine.py#L820)) as async, parameterized, read-only methods driven by FK metadata (F13).
- [ ] Endpoints `/api/v1/db/records/root`, `/records/children`.

#### F14 — PostgreSQL / MSSQL connectors
- [ ] Add `PostgreSQLConnector` (and optionally MSSQL) following `MySQLConnector`'s shape + DuckDB attach spec (`TYPE POSTGRES`). Port dialect hints from [engine.py:415](Test_db_comm/engine.py#L415) into the `generate_sql` prompt so SQL is dialect-correct.
- [ ] Register in `ConnectionManager._create_connector` ([connection_manager.py:111](app/database_comm/connection_manager.py#L111)).

---

## 4. Feature-by-Feature Port Map (quick reference)

| Reference symbol | New home in target | Notes |
|---|---|---|
| `classify_sql`, `_first_keyword` | `security.py` | reject MULTI; cross-check intent |
| `SchemaLinker` (`schema_linker.py`) | `app/database_comm/schema_linker.py` | index union of all selected schemas |
| `schema_for_question`, `_format_structured_tables` | `db_agent.py` | threshold + FK-hop expansion |
| `history_store.log_query/get_history/get_query` | `metadata_store.py` | async, +connection_id/user_id |
| `/api/export`, `_excel_cell` | endpoint `GET /db/export` | read from query_log snapshot |
| `charts.py`, `_recommend_chart` | `app/database_comm/charts.py` | trim chart types; rows→dicts adapter |
| `locate_value`, `detect_locate_intent` | `db_agent.py` + endpoint | async, parameterized, federated-aware |
| `introspect_schema` | extend connectors + schema endpoint | FK relationships |
| `_fix_sql` | `db_agent.py` | re-classify fix |
| `rephrase_question`, `/api/rephrase` | `db_agent.py` + endpoint | |
| `suggest_questions`, `/api/suggestions` | `db_agent.py` + endpoint | cache per conn-set |
| `format_glossary` + glossary tables | `db_agent.py` + `metadata_store.py` | |
| `generate_dashboard` + dashboard tables | `db_agent.py` + `metadata_store.py` | Phase 3 |
| `record_roots/record_children` | `db_agent.py` + endpoints | Phase 3 |
| dialect hints, PG/MSSQL | new connectors + prompt | Phase 3 |

---

## 5. Things to deliberately AVOID (anti-regression checklist)
- ❌ Don't replace the async `DBAgent` with the sync LangGraph engine.
- ❌ Don't lose **federation** (cross-DB joins) — the reference can't do this.
- ❌ Don't lose **multi-step reads**, **typed confirmation**, **autonomy modes**, or **safety analysis**.
- ❌ Don't introduce per-session single-engine globals; keep `ConnectionManager` connection pooling.
- ❌ Don't key new metadata only by `session_id` — always include `connection_id` (multi-tenant).
- ❌ Don't call the LLM provider directly — go through `LLMGateway`/`TaskType`.
- ❌ Don't let `charts.py` or `log_query` ever raise into the request path.

---

## 6. Repo hygiene (storage & artifacts)
- [ ] `git rm` the dead `duckdb_federation.py`.
- [ ] Add to `.gitignore`: `storage/metadata.db-shm`, `storage/metadata.db-wal`, `storage/db_connections/uploads/*`, `**/__pycache__/`.
- [ ] Stop committing binary `storage/metadata.db` churn (it's `M` in git status) — consider gitignoring the DB itself and shipping only `init_db()`.
- [ ] After full port + verification, `git rm -r Test_db_comm/` (it carries committed uploaded `.sqlite` files and a `.conn_key` — should not ship).

## 7. Dependencies to reconcile
`requirements-dev.txt` and `requirements.local.txt` are deleted in the working tree. Fold the still-needed ones into `requirements.txt`:
- [ ] `sqlparse` (F6), `chromadb` (F1, optional), `openpyxl` (present, F3), `aiosqlite` (if used).
- [ ] PG/MSSQL drivers only if F14 is done: `psycopg2-binary`, `pyodbc`.

---

## 8. Suggested order of execution
1. **Phase 0** (cleanup + `metadata_store` skeleton).
2. **F6** (SQL classification — security, unblocks safe auto-fix).
3. **F2 + F3** (history + export — they share `query_log`).
4. **F1** (RAG schema linking — biggest accuracy win).
5. **F4** (charts) → **F5** (value locator) → **F13** (schema FKs).
6. **F8, F9, F7, F10** (medium UX).
7. **F11, F12, F14** (defer).
8. Final: delete `Test_db_comm/`, repo hygiene, deps.

---

## 9. Acceptance criteria
- All existing target tests/endpoints still pass; federation, confirmation, multi-step reads unchanged.
- Large-schema (>15 tables) NL queries send only relevant tables to the LLM (verify via logged prompt size).
- Every chat turn appears in History and is exportable to CSV/XLSX.
- A read result returns a chart spec; the UI renders it without crashing on odd types.
- "which table has <value>" returns grouped hits across tables (single + federated).
- A generated multi-statement SQL is rejected by `classify_sql` before execution.
- `duckdb_federation.py` and `Test_db_comm/` are gone; deps consolidated.
</content>
</invoke>
