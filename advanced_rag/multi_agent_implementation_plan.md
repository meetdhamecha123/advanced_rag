# 🏗️ Advanced RAG — Complete Product Implementation Plan

> **Master document** — Multi-Agent Architecture + Quality Strategies + Premium Features
>
> Last updated: April 29, 2026

---

# PART 1 — MULTI-AGENT ARCHITECTURE

## 📊 Current State Analysis

Your project today is a **single-agent RAG system**:

```
User Query → Reasoning → Retrieval → Gemini (1 key) → Answer
```

**Pain Point:** One Gemini API key hits rate limits within minutes under load.

---

## 🎯 Target Architecture

```
User Query
    │
    ▼
┌──────────────────────────────────────────────┐
│            ORCHESTRATOR AGENT                 │
│  (Routes queries to specialized agents)       │
└──────┬──────────┬──────────┬─────────────────┘
       │          │          │
       ▼          ▼          ▼
  ┌─────────┐ ┌────────┐ ┌──────────┐
  │ Reasoner│ │Retriever│ │Synthesizer│  ← Specialized Agents
  │  Agent  │ │  Agent  │ │   Agent   │
  └────┬────┘ └───┬────┘ └─────┬─────┘
       │          │            │
       ▼          │            ▼
┌──────────────────────────────────────────────┐
│              LLM GATEWAY                      │
│  Round-robin across 21 API keys               │
│  Gemini (7) │ Groq (7) │ OpenRouter (7)       │
│  Auto-failover on 429/500                     │
└──────────────────────────────────────────────┘
```

---

## 📋 Phase Breakdown

### Phase 1 — LLM Gateway (Multi-Provider Key Pool)
> **Goal:** Replace single `GeminiClient` with a gateway that load-balances across 21 keys / 3 providers

| File | Action | Description |
|------|--------|-------------|
| `.env` | Modify | Add all 21 API keys (7 Gemini + 7 Groq + 7 OpenRouter) |
| `app/config/settings.py` | Modify | Parse multi-key env vars into lists |
| `app/llm/providers/base.py` | **New** | Abstract `LLMProvider` interface |
| `app/llm/providers/gemini.py` | **New** | Gemini provider (OpenAI SDK, existing pattern) |
| `app/llm/providers/groq.py` | **New** | Groq provider (native `groq` SDK) |
| `app/llm/providers/openrouter.py` | **New** | OpenRouter provider (OpenAI SDK, custom base_url) |
| `app/llm/key_pool.py` | **New** | Round-robin key rotation + cooldown tracking per key |
| `app/llm/gateway.py` | **New** | Unified `LLMGateway` — replaces `GeminiClient` |
| `app/llm/gemini_client.py` | Modify | Thin wrapper delegating to `LLMGateway` (backward compat) |
| `requirements.txt` | Modify | Add `groq` package |

**Key Design Decisions:**
- **Round-robin with cooldown:** Each key tracks `last_used` and `cooldown_until`. On 429, key gets 60s cooldown.
- **Provider priority:** Gemini → Groq → OpenRouter (configurable). If all keys in a provider are on cooldown, try next provider.
- **Unified interface:** All providers expose the same `generate()` / `generate_stream()` async methods.
- **Zero downtime:** `GeminiClient` becomes a facade — all existing code keeps working.

### Phase 2 — Agent Framework (Base Agent Abstraction)
> **Goal:** Create a reusable agent base class with tool-calling, memory, and state management

| File | Action | Description |
|------|--------|-------------|
| `app/agents/__init__.py` | **New** | Agent package |
| `app/agents/base_agent.py` | **New** | Abstract `BaseAgent` with execute/plan/reflect cycle |
| `app/agents/agent_context.py` | **New** | Shared context object passed between agents |
| `app/agents/agent_registry.py` | **New** | Registry to discover and instantiate agents by role |
| `app/agents/tools/__init__.py` | **New** | Tool definitions agents can invoke |
| `app/agents/tools/retrieval_tool.py` | **New** | Wraps `RetrievalPipeline` as a callable tool |
| `app/agents/tools/search_tool.py` | **New** | Wraps hybrid search as a tool |
| `app/agents/tools/cache_tool.py` | **New** | Cache lookup/store tool |

**Agent Lifecycle:**
```
Plan → Execute → Observe → Reflect → (loop or return)
```

### Phase 3 — Specialized Agents
> **Goal:** Create purpose-built agents that replace the current monolithic pipeline

| Agent | File | Replaces | Responsibility |
|-------|------|----------|----------------|
| **Router Agent** | `app/agents/router_agent.py` | — | Classifies query → picks strategy |
| **Reasoning Agent** | `app/agents/reasoning_agent.py` | `chain_of_thought.py` | Deep query analysis & decomposition |
| **Retrieval Agent** | `app/agents/retrieval_agent.py` | `RetrievalPipeline` | Decides search strategy, fetches chunks |
| **Synthesis Agent** | `app/agents/synthesis_agent.py` | `AnswerSynthesizer` | Generates grounded answers |
| **Validator Agent** | `app/agents/validator_agent.py` | `ConfidenceScorer` | Fact-checks answer against sources |
| **Decomposition Agent** | `app/agents/decomposition_agent.py` | `QueryDecomposer` | Breaks complex queries into sub-tasks |

### Phase 4 — Orchestrator + Live Thinking UI
> **Goal:** Wire all agents together with an intelligent orchestrator that streams thinking steps

| File | Action | Description |
|------|--------|-------------|
| `app/agents/orchestrator.py` | **New** | Main orchestrator — manages agent pipeline |
| `app/services/query_service.py` | Modify | Use orchestrator instead of direct pipeline calls |
| `app/services/chat_service.py` | Modify | Integrate with orchestrator for multi-turn |

**Orchestration Flow:**
```
1. Router Agent    → Classify query (simple/complex/multi-doc/analytical)
2. Reasoning Agent → Generate reasoning trace (if complex)
3. Decomposition   → Split into sub-queries (if needed)
4. Retrieval Agent → Fetch context (parallel for sub-queries)
5. Synthesis Agent → Generate answer from context
6. Validator Agent → Check answer quality & hallucination
7. Return          → If validator passes, return. If not, retry step 5.
```

**Live Thinking (streamed to frontend via SSE):**
```
event: thinking
data: {"agent": "router", "step": "Classified as analytical query", "icon": "🔍"}

event: thinking
data: {"agent": "retrieval", "step": "Found 12 chunks from 3 documents", "icon": "📚"}

event: thinking
data: {"agent": "validator", "step": "Confidence 0.91 — no hallucination", "icon": "✅"}

data: {"text": "Based on the Q3 report..."}   ← actual answer streams after
```

### Phase 5 — Frontend Integration + Premium Features
> **Goal:** Expose agent status, thinking UI, and premium UX features

| File | Action | Description |
|------|--------|-------------|
| `app/api/v1/endpoints/agents.py` | **New** | Agent status & health endpoints |
| `app/api/v1/endpoints/llm_health.py` | **New** | Provider/key health dashboard API |
| `app/api/v1/schemas/agent_schemas.py` | **New** | Agent response models |
| Frontend: `ThinkingPanel` | **New** | Collapsible real-time agent thinking UI |
| Frontend: follow-up suggestions | **New** | Smart clickable follow-up questions |
| Frontend: citation deep-links | **New** | Click citation → highlights source text |
| Frontend: insight cards | **New** | Auto-generated document summary cards |

### Phase 6 — Production Hardening + Advanced Features
> **Goal:** Production-ready with monitoring, circuit breakers, and advanced features

| Feature | Description |
|---------|-------------|
| Circuit breakers | Disable a provider entirely if >50% keys are on cooldown |
| Metrics endpoint | `/api/v1/metrics` — key usage, latency per provider, error rates |
| Graceful fallback | If all LLM keys exhausted, return cached answers or queue for retry |
| Rate limit headers | Return `X-RateLimit-Remaining` to frontend |
| Provider config API | Admin endpoint to enable/disable providers at runtime |
| Document comparison | Compare 2+ documents side-by-side |
| Analytics dashboard | Query analytics, trends, knowledge gaps |
| Multi-modal RAG | Extract and understand charts/tables from PDFs |

### Phase 7 — Future Enhancements
> **Goal:** Additional product features for competitive advantage

| Feature | Description |
|---------|-------------|
| Auto-generated flashcards | Study cards from uploaded documents |
| Conversation branching | Fork conversations to explore different angles |
| Export/Report generation | Turn Q&A sessions into formatted PDF reports |
| Voice query | Speech-to-text via Web Speech API |

---

## 🗂️ New Directory Structure (after all phases)

```
app/
├── agents/                          ← NEW: Multi-agent framework
│   ├── __init__.py
│   ├── base_agent.py                ← Abstract agent with plan/execute/reflect
│   ├── agent_context.py             ← Shared state between agents
│   ├── agent_registry.py            ← Agent discovery & instantiation
│   ├── orchestrator.py              ← Main pipeline orchestrator
│   ├── router_agent.py              ← Query classification
│   ├── reasoning_agent.py           ← Deep analysis (replaces CoT)
│   ├── retrieval_agent.py           ← Smart retrieval (replaces pipeline)
│   ├── synthesis_agent.py           ← Answer generation
│   ├── decomposition_agent.py       ← Query splitting
│   ├── validator_agent.py           ← Answer quality checker
│   └── tools/                       ← Tools agents can invoke
│       ├── retrieval_tool.py
│       ├── search_tool.py
│       └── cache_tool.py
├── llm/                             ← MODIFIED: Multi-provider gateway
│   ├── gateway.py                   ← NEW: Unified LLM gateway
│   ├── key_pool.py                  ← NEW: Round-robin key manager
│   ├── providers/                   ← NEW: Provider implementations
│   │   ├── base.py                  ← Abstract provider interface
│   │   ├── gemini.py                ← Gemini via OpenAI SDK
│   │   ├── groq.py                  ← Groq native SDK
│   │   └── openrouter.py            ← OpenRouter via OpenAI SDK
│   ├── gemini_client.py             ← KEPT: Facade → gateway (backward compat)
│   ├── prompt_manager.py            ← KEPT
│   ├── prompt_templates/            ← KEPT + new agent prompts
│   └── streaming_handler.py         ← KEPT
```

---

## 🔑 Environment Variables (Phase 1)

```env
# ── Gemini Keys ──
GEMINI_API_KEY1=AIza...
GEMINI_API_KEY2=AIza...
GEMINI_API_KEY3=AIza...
GEMINI_API_KEY4=AIza...
GEMINI_API_KEY5=AIza...
GEMINI_API_KEY6=AIza...
GEMINI_API_KEY7=AIza...
GEMINI_MODEL=gemini-2.5-flash

# ── Groq Keys ──
GROQ_API_KEY1=gsk_...
GROQ_API_KEY2=gsk_...
GROQ_API_KEY3=gsk_...
GROQ_API_KEY4=gsk_...
GROQ_API_KEY5=gsk_...
GROQ_API_KEY6=gsk_...
GROQ_API_KEY7=gsk_...
GROQ_MODEL=llama-3.3-70b-versatile

# ── OpenRouter Keys ──
OPENROUTER_API_KEY1=sk-or-...
OPENROUTER_API_KEY2=sk-or-...
OPENROUTER_API_KEY3=sk-or-...
OPENROUTER_API_KEY4=sk-or-...
OPENROUTER_API_KEY5=sk-or-...
OPENROUTER_API_KEY6=sk-or-...
OPENROUTER_API_KEY7=sk-or-...
OPENROUTER_MODEL=google/gemma-4-31b-it:free

# ── LLM Gateway Config ──
LLM_PROVIDER_PRIORITY=gemini,groq,openrouter
LLM_KEY_COOLDOWN_SECONDS=60
LLM_MAX_RETRIES_PER_REQUEST=5
```

---

## ⚡ Key Pool Algorithm (Phase 1 Core Logic)

```python
# Simplified pseudocode for the round-robin + failover algorithm

class KeyPool:
    """Manages API keys across providers with round-robin rotation."""

    def get_next_key(self) -> tuple[provider, key]:
        for provider in priority_order:          # gemini → groq → openrouter
            for key in provider.keys:            # round-robin within provider
                if key.cooldown_until < now():
                    key.last_used = now()
                    return (provider, key)

        raise AllKeysExhaustedError()            # all 21 keys on cooldown

    def report_rate_limit(self, provider, key):
        key.cooldown_until = now() + 60s         # 60s cooldown
        key.error_count += 1

    def report_success(self, provider, key):
        key.error_count = 0                      # reset on success
```

---

## 📦 New Dependencies

| Package | Version | Purpose |
|---------|---------|---------|
| `groq` | `>=0.11.0` | Groq Python SDK |

> `openai` SDK (already installed) handles both Gemini and OpenRouter.

---

# PART 2 — QUALITY STRATEGIES (Path to 95-99%)

## Strategy 1: Mixture of Agents (MoA) — "Committee Voting"

**Concept:** Ask 3 different LLMs the same question, then have a 4th LLM merge the best parts.

```
User Query + Retrieved Chunks
         │
    ┌────┼────────────────┐
    ▼    ▼                ▼
 Gemini  Groq/Llama   OpenRouter/Gemma
    │       │                │
    ▼       ▼                ▼
 Answer A  Answer B      Answer C
    │       │                │
    └───────┼────────────────┘
            ▼
    ┌──────────────┐
    │  Merger LLM  │  ← "Take the best parts of all 3 answers"
    └──────┬───────┘
           ▼
     Final Answer (highest quality)
```

| Aspect | Detail |
|--------|--------|
| **Quality boost** | +8-12% over single LLM |
| **Cost** | 4 LLM calls (all free-tier) |
| **Latency** | 3 parallel + 1 merge = ~6-8s |
| **Priority** | 🟢 **HIGH** — natural fit with our 3 providers |

---

## Strategy 2: Self-Reflection Loop — "Think Twice"

**Concept:** After generating an answer, ask a DIFFERENT LLM to critique it, then fix issues.

```
Query + Context → Answer v1 → Self-Check → Issues? → Regenerate → Answer v2
                                            No issues? → Return v1
```

| Aspect | Detail |
|--------|--------|
| **Quality boost** | +5-8%, especially reduces hallucination |
| **Cost** | 2 LLM calls |
| **Key insight** | Use a DIFFERENT provider for critique (Groq critiques Gemini) |
| **Priority** | 🟢 **HIGH** |

---

## Strategy 3: Dynamic Few-Shot Memory — "Learn From Success"

**Concept:** Store the best Q&A pairs. When a similar question comes in, inject them as examples.

```
New question arrives → Search past successful Q&As → Inject as examples in prompt → Better answer
```

| Aspect | Detail |
|--------|--------|
| **Quality boost** | +5-10% — system literally learns what "good" looks like |
| **Cost** | Zero extra LLM calls — just a vector search |
| **Grows over time** | More usage = more examples = better answers |
| **Implementation** | Store in Qdrant in a separate `qa_memory` collection |
| **Priority** | 🟢 **HIGH** — only technique that makes the system smarter over time |

---

## Strategy 4: Hierarchical Document Summarization

**Concept:** Pre-compute summaries at multiple levels during ingestion. At query time, LLM sees chunks + section summaries + document summary.

| Aspect | Detail |
|--------|--------|
| **Quality boost** | +7-10% for complex/analytical questions |
| **Cost** | One-time LLM calls during ingestion |
| **Priority** | 🟡 MEDIUM |

---

## Strategy 5: Knowledge Graph Extraction

**Concept:** Extract entities and relationships from documents. Catches multi-hop relationships that vector search misses.

| Aspect | Detail |
|--------|--------|
| **Quality boost** | +10-15% for relational questions |
| **Complexity** | High — needs graph traversal logic |
| **Priority** | 🟡 MEDIUM |

---

## Strategy 6: Adaptive Retrieval

**Concept:** Let the Router Agent decide HOW to search based on query type.

```
Factual      → Dense search, top_k=5
Analytical   → Hybrid search, top_k=15
Summarization → Page index, full sections
Multi-hop    → Iterative retrieval (search → read → search again)
```

| Aspect | Detail |
|--------|--------|
| **Quality boost** | +5-8% across all query types |
| **Cost** | 1 extra LLM call for classification |
| **Priority** | 🟢 **HIGH** — partially built already in `ChainOfThought` |

---

## Strategy 7: Confidence-Gated Escalation

**Concept:** If confidence < 0.8, escalate to a more powerful model.

| Aspect | Detail |
|--------|--------|
| **Quality boost** | +5-10% on hard queries |
| **Cost** | ~$1-5/month (only 20% of queries escalate) |
| **Already built** | `ConfidenceScorer` exists — just add escalation logic |
| **Priority** | 🟡 MEDIUM |

---

## 📊 Quality Impact Matrix

| Strategy | Boost | Cost | Latency | Complexity | Priority |
|----------|:---:|:---:|:---:|:---:|:---:|
| **1. Mixture of Agents** | +8-12% | Free | +4s | Medium | 🟢 HIGH |
| **2. Self-Reflection** | +5-8% | Free | +3s | Low | 🟢 HIGH |
| **3. Few-Shot Memory** | +5-10% | Free | +0s | Medium | 🟢 HIGH |
| **4. Hierarchical Summaries** | +7-10% | Free* | +0s | Medium | 🟡 MED |
| **5. Knowledge Graph** | +10-15% | Free* | +1s | High | 🟡 MED |
| **6. Adaptive Retrieval** | +5-8% | Free | +0s | Low | 🟢 HIGH |
| **7. Confidence Escalation** | +5-10% | ~$5/mo | +2s | Low | 🟡 MED |

---

# PART 3 — PREMIUM PRODUCT FEATURES

## Feature 1: Smart Follow-Up Suggestions

After every answer, suggest 3-4 related clickable questions.

| Complexity | Impact | Cost |
|:---:|:---:|:---:|
| Low | ⭐⭐⭐⭐⭐ | 1 extra LLM call |

---

## Feature 2: Interactive Citation Highlighting

Click a citation → document viewer opens → exact paragraph highlighted.

| Complexity | Impact | Cost |
|:---:|:---:|:---:|
| Medium | ⭐⭐⭐⭐⭐ | Zero (no LLM calls) |

---

## Feature 3: Document Comparison Engine

Upload 2+ documents → ask "What changed?" → structured diff output.

| Complexity | Impact | Cost |
|:---:|:---:|:---:|
| Medium | ⭐⭐⭐⭐⭐ | 2-3 LLM calls |

---

## Feature 4: Auto-Generated Flashcards & Q&A

Auto-generate study cards from uploaded documents with difficulty levels.

| Complexity | Impact | Cost |
|:---:|:---:|:---:|
| Medium | ⭐⭐⭐⭐ | LLM calls during ingestion |

---

## Feature 5: Query Analytics Dashboard

Admin dashboard: query trends, cache hit rates, confidence trends, knowledge gaps.

| Complexity | Impact | Cost |
|:---:|:---:|:---:|
| Medium | ⭐⭐⭐⭐ | Zero (data already collected) |

---

## Feature 6: Conversation Branching (Fork & Explore)

Branch a conversation at any point to explore different angles in parallel.

| Complexity | Impact | Cost |
|:---:|:---:|:---:|
| Medium | ⭐⭐⭐ | Zero |

---

## Feature 7: Export & Report Generation

Turn a Q&A session into a formatted PDF/Markdown report with citations.

| Complexity | Impact | Cost |
|:---:|:---:|:---:|
| Medium | ⭐⭐⭐⭐⭐ | 1 LLM call |

---

## Feature 8: Multi-Modal Understanding (Charts & Tables)

Extract images/charts from PDFs → Gemini vision describes them → searchable chunks.

| Complexity | Impact | Cost |
|:---:|:---:|:---:|
| High | ⭐⭐⭐⭐⭐ | Vision API during ingestion |

---

## Feature 9: Smart Document Insight Cards

Auto-generate summary, key entities, topics, and stats after upload.

| Complexity | Impact | Cost |
|:---:|:---:|:---:|
| Low | ⭐⭐⭐⭐ | 1 LLM call during ingestion |

---

## Feature 10: Voice Query (Speech-to-Text)

Microphone button in chat → browser Web Speech API → text query.

| Complexity | Impact | Cost |
|:---:|:---:|:---:|
| Low | ⭐⭐⭐ | Zero (browser API) |

---

# PART 4 — COMPLETE ROADMAP

## 🚀 Implementation Timeline

| Order | Phase | What's Built | Quality | Effort |
|:---:|-------|-------------|:---:|:---:|
| **1** | LLM Gateway | 21 keys, 3 providers, round-robin | ~85% | 2-3 days |
| **2** | Agent Framework | Base agent, tools, registry | ~85% | 1-2 days |
| **3** | Specialized Agents | Router, Reasoning, Retrieval, Synthesis, Validator | ~88% | 2-3 days |
| **4** | Orchestrator + Thinking UI | Agent pipeline + live thinking stream | ~88% | 1-2 days |
| **5** | Frontend + Premium UX | Thinking panel, follow-ups, citations, insight cards | ~88% | 1-2 days |
| **6** | Quality Strategies | MoA, self-reflection, adaptive retrieval | ~93-95% | 2-3 days |
| **7** | Advanced Features | Few-shot memory, doc comparison, analytics, reports | ~96-97% | 3-5 days |
| **8** | Production Hardening | Circuit breakers, metrics, knowledge graph | ~97-98% | 2-3 days |

> **Total estimated effort: 14-23 days**

## 🎯 Quality Progression

```
TODAY (single Gemini key)                              = ~70-75%
Phase 1-4 (Multi-Agent + Gateway)                      = ~88%
Phase 6   (+ MoA + Self-Reflection + Adaptive)         = ~93-95%
Phase 7   (+ Few-Shot Memory + Hierarchical Summaries)  = ~96-97%
Phase 8   (+ Knowledge Graph + Confidence Escalation)   = ~97-98%
```

---

## ✅ What Stays Unchanged

These components are **not touched** — they work perfectly:

- `app/pipelines/retrieval/` — Hybrid retrieval, reranker, page index
- `app/vectorstore/` — Qdrant integration
- `app/db/` — SQLite models & database
- `app/loaders/` — Document loaders (PDF, DOCX, etc.)
- `app/pipelines/ingestion/` — Document ingestion pipeline
- `app/cache/` — Semantic cache (CAG)
- `docker-compose.yml` — Docker setup (just add `groq` to requirements)

---

> **Say "start phase 1" when you're ready and I'll begin implementing the LLM Gateway with multi-provider key rotation.** Each phase will be implemented and tested before moving to the next.
