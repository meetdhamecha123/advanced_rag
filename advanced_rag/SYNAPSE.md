# Synapse

**Ask your databases anything in plain English. Get charts, dashboards and delivery to Slack or
Gmail — with every number independently verified before you see it.**

Synapse is a production-grade AI workspace. It connects to your databases, answers questions in
natural language, re-derives every headline number a second independent way, visualises the result,
and delivers it wherever the decision actually happens — Slack, Gmail, Drive, Docs, Sheets — with a
confirmation gate in front of anything destructive.

It also does document RAG, deep web research and website scraping. But the core is this: **a data
system that can tell you when not to trust it.**

---

## The problem

An LLM that writes your SQL is right most of the time. The danger is *how* it is wrong:
confidently.

- A `JOIN` fans out and silently inflates revenue by 40%
- 812 orders are dropped from a total because they had no matching customer row
- "Profit" quietly means gross margin this quarter and net margin the next
- A pie chart of a long-tailed distribution makes the third-biggest segment look irrelevant

No error. No red flag. Just a number that looks right and walks into a board deck.

Three things are true in most mid-market companies:

1. **The data is scattered** — a production database, a replica, a CSV someone exports monthly.
   BI tools want a warehouse first.
2. **Every "quick question" queues behind an analyst.**
3. **The decision doesn't happen in the tool.** It happens in Slack, in the email thread, on the
   PDF. That last mile is still copy-paste.

An assistant that solves all three but is occasionally, silently wrong is worse than no assistant —
because people stop checking.

---

# 1. Talk to your databases

### Natural language → SQL, executed and verified

Ask *"which 10 customers generated the most revenue last quarter, and how does that compare to the
quarter before?"* Synapse generates the SQL, runs it, verifies the result, and explains it.

### Cross-source federation — no warehouse required

Query **SQLite + MySQL + CSV/Parquet in a single statement** via DuckDB. Your production database,
last month's spreadsheet export and a supplier CSV can be joined together at query time. Nothing
to build first.

### Schema linking that actually knows your data

The model sees real per-column example values — actual enum values, real date formats, genuine ID
shapes — instead of guessing what `status` or `region` might contain. On large schemas, a RAG pass
over the schema itself selects only the relevant tables.

### It can change data too — safely

INSERT, UPDATE, DELETE, DDL. Every statement is classified **deterministically** with `sqlparse`,
so a write can never hide behind a read. Anything destructive **pauses the agent mid-execution**
and shows you:

- the exact SQL that will run
- the operation and risk level
- the estimated number of affected rows
- an editable field to change it before it runs

Nothing executes without a click. High-risk operations require you to type the keyword to confirm.

### The trust layer — verify before you answer

This is the part that matters. After a read, Synapse runs a second set of **independent**
verification queries. It does not trust the SQL it just wrote.

| Check | What it catches |
|---|---|
| **Metric resolution** | Was "revenue" resolved from your governed glossary, or guessed from column names? |
| **Cross-source reconciliation** | Re-derives the headline number a second way (orders vs. payments). Disagreement beyond tolerance → the answer is blocked, both numbers shown |
| **Completeness / fan-out** | Orphan rows a JOIN silently dropped; duplicate rows inflating a SUM — reported with the row count, the dollar impact, and the exact offending rows to drill into |

Every answer carries a verdict: **✅ Verified · ⚠️ Verified with caveats · ❌ Don't trust this yet.**

### Governed semantic layer

A business glossary plus **certified metrics** — the authoritative SQL for a term, together with
its required filters, join path and grain. These are the rules that silently break totals when a
model improvises. Define "Net Revenue" once; every future answer compiles it the same way.

### Audit trail

Every query, its SQL, its intent classification, its execution time and its result count is logged.
You can always answer "where did this number come from?"

---

# 2. Charts and dashboards

### Charts chosen from the data, not guessed

Synapse inspects the **shape** of the result — column count, per-column type, cardinality, row
count — and picks the visualisation that fits: bar, line, area, pie, doughnut, scatter, histogram,
KPI card or plain table.

### A chart critic that blocks dishonest visuals

A second stage audits every recommendation and downgrades misleading ones, recording *why*:

- a **trend line over unordered categories** → becomes a bar chart
- a **pie chart of negative or long-tailed data** → becomes a ranked bar
- an **ID column charted as a measure** → rejected
- a **KPI card over hundreds of rows** → becomes a table

### Auto-generated mini-dashboards

Every query result renders a ranked bento grid automatically — a KPI scorecard row, the verified
hero chart, then complementary views (part-to-whole, trend, hierarchy, cross-tab, correlation, 3D).
No configuration.

### Whole-database dashboards

Point Synapse at a database and ask for an overview. An LLM inspects the schema, **plans the
analytical questions**, and each panel is answered through the *same* verified NL2SQL path — so
every tile is a real, checked query result. Panels that can't make an honest chart (single-value
results, boolean true/false splits, constant measures) are dropped before you see them.

Panel count scales to the request: *"give me 5 charts"* → 5. *"full analysis"* → a dense board.

### Chart Studio

A manual 2D/3D builder with x/y/z axis control, palette switching and per-series filtering, for
when you want to explore rather than ask.

### Export that looks like your screen

Dashboards are captured **client-side from the actually-rendered charts** — pixel-perfect, in a
clean light theme regardless of your UI theme — into a PDF, then posted to Slack or emailed. No
second rendering engine to drift out of sync.

---

# 3. The AI agent and connected tools

An autonomous **think → act → observe** loop with a live reasoning timeline you can watch.

### 47 actions across 5 providers

| Provider | What it can do |
|---|---|
| **Gmail** | Read, search, filter by sender/date, fetch attachments, threads, labels · draft, send, reply, forward, CC/BCC, rich formatting, PDF attachments |
| **Google Drive** | Search, read, download, upload, move, delete, folder management, permissions, shared drives, PDF upload |
| **Google Docs** | Read, create, edit, append, extract structured content |
| **Google Sheets** | Read, write, update rows, append, formulas, report generation |
| **Slack** | Send messages, read channels, thread replies, mentions, reactions, file upload, PDF upload, broadcast to all channels, send a Drive file straight to a channel |

### Multi-step workflows from one sentence

> *"Find the latest quarterly figures, cross-check them against the sales database, build a
> dashboard, and send it to #finance as a PDF."*

Research the web → query the database → verify the numbers → chart them → render the PDF → post to
Slack. Every step visible, with a confirmation prompt before anything leaves the building.

### Delivery constraints that can't be dropped

"Send it to #finance **as a PDF with charts**" is parsed **deterministically before the LLM sees
it**, so a multi-part instruction can never be quietly reduced to a plain message. And before the
agent is allowed to finish, a **verifier confirms the send actually happened** — the agent saying
*"posted to Slack ✓"* without an API call does not count as done.

### Deep research

Not a single web search — a real research loop:

1. **Plan** — decompose the question into focused sub-questions
2. **Fan out** — search every sub-question in parallel across **Tavily** (freshness) and **Exa**
   (neural/semantic)
3. **Read** — **Firecrawl** the most relevant pages for full content, not just snippets
4. **Reflect** — an LLM critic finds the gaps and issues follow-up queries, looping until covered
5. **Synthesise** — a cross-checked answer with inline `[n]` citations and a source list

Every provider is best-effort: if one is down, research continues on the others.

### Website → spreadsheet scraping

Give it a URL and describe the columns you want. Synapse crawls, extracts structured rows, and
saves them as CSV/Excel — **auto-registered as a queryable data source**, so you can immediately
ask questions of what you just scraped.

### Human-in-the-loop by default

Sending email, posting to Slack, uploading files, sharing documents, deleting content — all pause
for explicit confirmation showing exactly what will happen, to whom.

### Memory

Long-term user memory plus full per-session conversation history, so follow-ups like *"send that to
the team"* resolve against what you actually just saw.

---

# 4. Documents (RAG)

- Upload PDF, DOCX, XLSX, PPTX, CSV, TXT, MD, PNG, JPG — up to 100 MB each
- Each document indexed independently under its own `document_id`
- Tick documents in the UI; retrieval is filtered to exactly that set. **Verified isolation**:
  asking about document B while only A is selected returns "not found" — even though B's vectors
  exist in the index
- **Hybrid retrieval** — dense (`all-MiniLM-L6-v2`) + sparse BM25, fused with Reciprocal Rank
  Fusion in a single Qdrant query, then cross-encoder reranked
- **Adaptive strategy** per question type — factual, analytical, summary, multi-hop and
  conversational each get their own `top_k`, thresholds and expansion settings
- **Whole-document summaries** built at ingestion and injected at query time, so *"what's in this
  file?"* is answered from the document's real structure rather than whichever chunks ranked highest
- **Exhaustive enumeration sweep** for "list ALL X" questions, where any ranked top-k is a lie
- Inline citations that jump to the source page in the built-in PDF viewer
- Live per-document ingestion progress over WebSocket

---

# 5. Built to run in production

- **Async ingestion** on an ARQ/Redis worker queue — upload → chunk → embed → index, non-blocking
- **Self-healing index**: on startup, any document marked `indexed` holding zero vectors is detected
  and automatically re-ingested
- **Multi-provider LLM gateway** — Anthropic, Gemini, Groq, OpenRouter, NVIDIA, Bedrock — with a key
  pool, per-key cooldowns, circuit breakers, automatic failover and cross-vendor override guards
- **Per-question model routing** — a classifier picks the cheapest tier that can answer
- Fernet-encrypted credentials and OAuth tokens
- Full audit log of every query and every action
- Rate limiting, RBAC-ready permissions, structured logging, request tracing
- **Eval harness** scoring accuracy by *execution match*, not string equality

---

## Measured results

Real numbers from this codebase, not estimates:

| | Before | After |
|---|---|---|
| Retrieval latency (multi-sub-query) | 27.1s | **3.7s** |
| Time to first token | 29.0s | **12.9s** |
| Turn time (verified read) | ~60s | **14s** |
| Document-overview answer | 3 scattered topics | 25+ sections, in order |
| Claim groundedness on that answer | 0.00 (high risk) | **0.92** (low risk) |

The retrieval win came from reranking the merged candidate pool **once** instead of once per
sub-query — the cross-encoder was running 5–11 times and four-fifths of that work was discarded.

---

## Use cases by industry

Concrete examples of what you'd actually type.

### 💰 Finance & Accounting

> *"Reconcile last quarter's revenue between the orders table and the Stripe export, and flag any
> gap over 1%."*

> *"Show monthly revenue by product category for the last two years as a chart, and email it to the
> CFO as a PDF."*

**Why it matters:** cross-source reconciliation is the whole job. Fan-out and orphan-row detection
catch exactly the class of error that survives human review — the total that's wrong by 4% because
a JOIN duplicated rows.

### 📈 Sales & RevOps

> *"Top 20 accounts by net revenue this quarter vs last, with win rate by region."*

> *"Build a full pipeline dashboard and post it to #sales every Monday morning."*

**Why it matters:** "net revenue" comes from a certified metric with its required filters, not from
whatever the model infers from column names. Every rep sees the same number.

### 🏭 Manufacturing & Supply Chain

> *"Join the ERP production table with the supplier delivery CSV and show me late shipments by
> vendor."*

> *"Which SKUs fell below reorder point this week? Send the list to #ops."*

**Why it matters:** DuckDB federation queries the ERP database and the supplier spreadsheet in one
statement. No warehouse project, no ETL pipeline.

### ⚖️ Legal & Compliance

> *"Across these 14 contracts, which have auto-renewal clauses and what are the notice periods?"*

> *"Summarise the indemnity terms in this MSA and cite the exact clauses."*

**Why it matters:** per-document scoping is enforced, so an answer about Matter A can never quietly
draw on a document from Matter B. Citations jump to the source page.

### 🏥 Healthcare & Insurance

> *"What does this policy cover for outpatient physiotherapy, and what's excluded?"*

> *"How many claims over ₹50,000 were denied last month, broken down by reason?"*

**Why it matters:** an ungrounded claim gets flagged rather than smoothed over. In this field a
confident wrong answer isn't an inconvenience.

### 🛒 E-commerce & Retail

> *"Scrape competitor pricing from this URL into a spreadsheet, then compare it against our
> catalogue."*

> *"Which products have the highest return rate, and is it concentrated in specific sizes?"*

**Why it matters:** scraping registers the result as a queryable source, so competitor data becomes
something you can join against your own in the next question.

### 🎯 Marketing & Growth

> *"Research what our three main competitors launched this quarter and summarise with sources."*

> *"Campaign performance by channel, charted, posted to #marketing."*

**Why it matters:** deep research reads full pages across multiple engines and cross-checks, rather
than handing you a list of links.

### 💼 Consulting & Agencies

> *"Build a full analytics board from this client's database and export it as a PDF deck."*

**Why it matters:** each engagement's documents stay isolated, and a whole-database dashboard that
would take a day to assemble becomes one instruction.

### 🏢 Internal Ops — any sector

> *"How many active users signed up last month, by plan?"*

> *"Update the status of order 4471 to shipped."*

**Why it matters:** this is the analyst bottleneck. And the write path is safe — that update pauses
and shows you the exact SQL and affected row count before it runs.

---

## Architecture

```
Frontend   React 18 · TypeScript · Vite · MUI · ECharts · React Query · Zustand
API        FastAPI (async) · SSE streaming · WebSockets
Agents     LangGraph orchestration · intent → route → reason → decompose → retrieve → synthesise
Databases  DuckDB federation over SQLite · MySQL · CSV / Parquet
Retrieval  Qdrant (dense + sparse hybrid) · BM25 page index · cross-encoder rerank
Queue      ARQ + Redis
Storage    SQLite metadata · Qdrant vectors · encrypted credential store
LLM        Anthropic · Gemini · Groq · OpenRouter · NVIDIA · Bedrock (pooled + failover)
Tools      MCP-style provider layer: Gmail · Drive · Docs · Sheets · Slack · Web
Research   Tavily (fresh) · Exa (neural) · Firecrawl (full-page read)
Deploy     Docker Compose · AWS EC2 + Amplify · Cloudflare Tunnel
```

---

## Roadmap

Planned, **not yet built** — listed so the direction is clear:

- Postgres / Snowflake / BigQuery connectors alongside the current federation
- Scheduled reports and alerting on verified metrics
- Multi-tenant isolation with per-org data boundaries and SSO
- Custom-domain deployment with stable OAuth redirect URIs
- Horizontal worker scaling with shared confirmation-gate state in Redis
- A public API and webhooks for embedding Synapse in other products

---

## Status

Actively developed. Running on AWS (EC2 backend, Amplify frontend) for demos.

**Interested in a walkthrough, a pilot, or the engineering detail behind any of the above?**

**Meet Dhamecha** — Python / AI Engineer
📧 meetdhamecha82@gmail.com · 📱 +91 8401447120

---

*Built with FastAPI, LangGraph, Qdrant, DuckDB and React.*
