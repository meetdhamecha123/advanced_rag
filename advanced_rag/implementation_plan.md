# Implementation Plan: Workflow.md Architecture Upgrade

Upgrade the Advanced RAG project from a sequential pipeline to a DAG-based, parallel-execution orchestration system — making it **smoother** (cleaner separation of concerns), **faster** (parallel task execution), and **more accurate** (per-task error handling + validation).

> [!IMPORTANT]
> Every step is **backward-compatible**. The existing RAG pipeline (`Router → Reasoning → Decomposition → Retrieval → Synthesis → Validator`) continues to work at every step. We are building a new orchestration layer **above** it.

---

## Step 1 — Tool Registry & Manifest

**Goal**: Decouple tools from agents. Today, tools are hardcoded inside agent classes. After this step, tools are declared in a JSON manifest and resolved dynamically.

**Why it makes the project better**:
- **Smoother**: Adding a new tool = adding a JSON entry, not modifying agent code
- **More accurate**: Pre-flight auth validation catches credential issues before execution

---

### [NEW] `app/tools/tool_manifest.json`

Declarative catalog of every tool the system can use:

```json
{
  "tools": [
    {
      "tool_id": "rag_retrieval",
      "action": "RETRIEVE_DOCUMENTS",
      "service": "qdrant",
      "description": "Search document chunks via hybrid vector search",
      "module": "app.agents.tools.retrieval_tool",
      "class": "RetrievalTool",
      "tags": ["search", "retrieval", "documents", "rag"],
      "auth_required": false,
      "timeout_ms": 10000
    },
    {
      "tool_id": "semantic_cache_lookup",
      "action": "CACHE_LOOKUP",
      "service": "cache",
      "description": "Check semantic cache for previously answered queries",
      "module": "app.agents.tools.cache_tool",
      "class": "CacheTool",
      "tags": ["cache", "lookup", "fast"],
      "auth_required": false,
      "timeout_ms": 1000
    },
    {
      "tool_id": "web_search",
      "action": "SEARCH_WEB",
      "service": "web",
      "description": "Search the web for real-time information",
      "module": "app.agents.tools.search_tool",
      "class": "SearchTool",
      "tags": ["web", "search", "internet"],
      "auth_required": false,
      "timeout_ms": 15000
    }
  ]
}
```

### [NEW] `app/tools/tool_registry.py`

```python
class ToolSpec:
    """Parsed tool entry from tool_manifest.json."""
    tool_id: str
    action: str
    service: str
    module: str
    class_name: str
    tags: list[str]
    auth_required: bool
    timeout_ms: int

class ToolRegistry:
    """Dynamic tool resolution — replaces hardcoded tool imports."""

    def lookup(self, action: str, service: str) -> ToolSpec: ...
    def score_match(self, task_keywords: list[str], tool: ToolSpec) -> float: ...
    def resolve(self, action: str, service: str) -> object: ...   # instantiated tool
    def validate_access(self, tool_spec: ToolSpec, credentials: dict) -> bool: ...
    def list_tools(self) -> list[ToolSpec]: ...
```

### [MODIFY] `app/agents/retrieval_agent.py`

Change from:
```python
from app.agents.tools.retrieval_tool import RetrievalTool
self._retrieval_tool = RetrievalTool()
```
To:
```python
from app.tools.tool_registry import ToolRegistry
registry = ToolRegistry()
self._retrieval_tool = registry.resolve("RETRIEVE_DOCUMENTS", "qdrant")
```

### Verification
- `python -c "from app.tools.tool_registry import ToolRegistry; r = ToolRegistry(); print(r.list_tools())"`
- Existing RAG query still works — RetrievalAgent now gets the same tool via the registry instead of direct import

---

## Step 2 — Intent Parser Layer

**Goal**: Add a new agent that extracts **structured action objects** from user prompts. Today, the RouterAgent only classifies query *type* (factual/analytical). After this step, the system can extract *multiple distinct actions* from a single prompt.

**Why it makes the project better**:
- **More accurate**: "Compare chapter 3 and chapter 5" becomes 2 retrieval tasks, not 1 — each focused on the right section
- **Smoother**: Cleanly separates "what does the user want?" from "what kind of query is this?"

---

### [NEW] `app/agents/intent_parser.py`

```python
@dataclass
class ParsedTask:
    """A single user-requested action extracted from the prompt."""
    task_id: str           # e.g. "t1"
    action: str            # e.g. "RETRIEVE_DOCUMENTS", "SUMMARIZE", "COMPARE"
    service: str           # e.g. "qdrant", "llm"
    params: dict           # e.g. {"query": "chapter 3 content", "scope": "doc_123"}
    depends_on: list[str]  # task_ids this task needs results from

class IntentParserAgent(BaseAgent):
    role = AgentRole.INTENT_PARSER
    name = "Intent Parser"
    icon = "🎯"

    async def execute(self, context: AgentContext) -> None:
        """Extract structured task objects from the user prompt."""
        # For simple queries  --> single task (backward compat)
        # For complex prompts --> multiple tasks with dependencies
```

### [MODIFY] `app/agents/base_agent.py`

Add new role to the enum:
```python
class AgentRole(str, Enum):
    INTENT_PARSER = "intent_parser"   # NEW
    ROUTER = "router"
    REASONING = "reasoning"
    DECOMPOSITION = "decomposition"
    RETRIEVAL = "retrieval"
    SYNTHESIS = "synthesis"
    VALIDATOR = "validator"
```

### [MODIFY] `app/agents/agent_context.py`

Add fields to carry parsed tasks:
```python
@dataclass
class AgentContext:
    # ... existing fields ...

    # NEW — Intent Parser output
    parsed_tasks: list = field(default_factory=list)    # list[ParsedTask]
    is_multi_task: bool = False                         # True if >1 task extracted
```

### [MODIFY] `app/agents/agent_registry.py`

Add lazy-load for the new agent:
```python
elif role == AgentRole.INTENT_PARSER:
    from app.agents.intent_parser import IntentParserAgent
    self.register(IntentParserAgent())
```

### Verification
- Simple query `"What is machine learning?"` → single `RETRIEVE_DOCUMENTS` task (backward compat)
- Complex query `"Summarize chapter 3 and compare it with chapter 5"` → 3 tasks: retrieve ch3, retrieve ch5, compare both

---

## Step 3 — DAG Task Planner

**Goal**: Replace hardcoded linear graph edges with a dynamic dependency graph. Tasks discovered by the Intent Parser are organized into a DAG, with independent tasks grouped into parallel "waves".

**Why it makes the project better**:
- **Faster**: Independent tasks (e.g. retrieve ch3 + retrieve ch5) run in parallel instead of sequentially
- **Smoother**: Execution order is computed from data dependencies, not hardcoded

---

### [NEW] `app/orchestration/task_planner.py`

```python
@dataclass
class TaskNode:
    task: ParsedTask
    status: str = "PENDING"    # PENDING --> READY --> RUNNING --> DONE --> FAILED
    result: Any = None
    depends_on: list[str] = field(default_factory=list)
    blocks: list[str] = field(default_factory=list)  # tasks that depend on this

class TaskGraph:
    """DAG of tasks with dependency tracking."""
    nodes: dict[str, TaskNode]

    def get_ready_tasks(self) -> list[TaskNode]:
        """Return all tasks whose dependencies are satisfied (DONE)."""

    def mark_done(self, task_id: str, result: Any) -> list[TaskNode]:
        """Mark task complete and return newly unblocked tasks."""

    def get_waves(self) -> list[list[TaskNode]]:
        """Group tasks into execution waves (topological sort)."""

class TaskPlanner:
    def build_graph(self, tasks: list[ParsedTask]) -> TaskGraph:
        """Build a DAG from parsed tasks."""

    def resolve_dependencies(self, graph: TaskGraph) -> TaskGraph:
        """Scan each task for inputs it needs from other tasks."""

    def prioritize(self, graph: TaskGraph) -> TaskGraph:
        """Assign priority scores (tasks blocking more tasks = higher)."""
```

### [MODIFY] `app/graph/rag_graph.py`

Add a conditional branch: if `context.is_multi_task` is True, use the TaskPlanner-based execution path instead of the linear pipeline:

```python
class RAGGraphRunner:
    async def run(self, ...):
        # ... existing code ...

        if context.is_multi_task and context.parsed_tasks:
            return await self._run_dag(context)
        else:
            # existing linear pipeline (fully preserved)
            result = await _compiled_graph.ainvoke(initial_state)
```

### [NEW] `app/orchestration/__init__.py`

Empty init file for the new orchestration package.

### Verification
- Simple queries still use the linear pipeline (no behavior change)
- Multi-task queries use the DAG planner — visible in thinking steps: `"Wave 1: [t1, t2] | Wave 2: [t3]"`

---

## Step 4 — Parallel Execution Engine

**Goal**: Execute independent tasks concurrently using `asyncio.gather()`. Today, even when tasks have no dependencies, they run one after another.

**Why it makes the project better**:
- **Faster**: 2 independent retrieval tasks that each take 100ms → 100ms total (not 200ms)
- **Faster**: Wave-based execution means latency = slowest task in the wave, not sum of all tasks

---

### [NEW] `app/orchestration/executor.py`

```python
class WaveExecutor:
    """Executes task waves with parallel fan-out."""

    async def execute_wave(self, tasks: list[TaskNode], result_store: ResultStore) -> list[TaskResult]:
        """Run all tasks in a wave concurrently via asyncio.gather()."""
        coros = [self._execute_task(task, result_store) for task in tasks]
        results = await asyncio.gather(*coros, return_exceptions=True)
        return results

    async def execute_graph(self, graph: TaskGraph, result_store: ResultStore) -> ResultStore:
        """Execute the full DAG wave-by-wave."""
        waves = graph.get_waves()
        for i, wave in enumerate(waves):
            logger.info(f"⚡ Wave {i+1}: executing {len(wave)} tasks in parallel")
            results = await self.execute_wave(wave, result_store)
            for task, result in zip(wave, results):
                if isinstance(result, Exception):
                    graph.mark_failed(task.task.task_id, result)
                else:
                    graph.mark_done(task.task.task_id, result)

    async def _execute_task(self, task: TaskNode, result_store: ResultStore) -> Any:
        """Execute a single task — resolve tool from registry, run it."""
        tool_registry = ToolRegistry()
        tool = tool_registry.resolve(task.task.action, task.task.service)

        # Inject dependencies from result store
        deps = {dep_id: result_store.get(dep_id) for dep_id in task.depends_on}
        return await tool.run(params=task.task.params, dependencies=deps)
```

### [MODIFY] `app/graph/rag_graph.py`

Wire the executor into the DAG execution path:

```python
async def _run_dag(self, context: AgentContext) -> AgentContext:
    planner = TaskPlanner()
    graph = planner.build_graph(context.parsed_tasks)
    graph = planner.resolve_dependencies(graph)

    executor = WaveExecutor()
    result_store = ResultStore()
    await executor.execute_graph(graph, result_store)

    # Merge results back into context for synthesis
    context.retrieved_chunks = result_store.get_all_chunks()
    return context
```

### Verification
- Add timing logs to waves: `Wave 1: 2 tasks in 105ms` (proves parallelism — not 200ms)
- Single-task queries still go through the linear pipeline (no performance regression)

---

## Step 5 — Task-Scoped Result Store

**Goal**: Replace the mutable `AgentContext` God Object with a thread-safe, task-keyed result store for the DAG execution path. Agents in the linear pipeline still use `AgentContext` (backward compat).

**Why it makes the project better**:
- **More accurate**: No race conditions when parallel tasks write results
- **Smoother**: Data flow becomes explicit — task B reads from `result_store.get("t1")`, not from a shared mutable field

---

### [NEW] `app/orchestration/result_store.py`

```python
import asyncio
from dataclasses import dataclass, field
from typing import Any, Optional

@dataclass
class TaskResult:
    task_id: str
    status: str           # "success" | "failed" | "retrying"
    data: Any = None
    error: Optional[str] = None
    elapsed_ms: float = 0.0
    retries: int = 0

class ResultStore:
    """Thread-safe, task-keyed result store for parallel execution."""

    def __init__(self):
        self._results: dict[str, TaskResult] = {}
        self._lock = asyncio.Lock()

    async def put(self, task_id: str, result: TaskResult) -> None:
        async with self._lock:
            self._results[task_id] = result

    def get(self, task_id: str) -> Optional[TaskResult]:
        return self._results.get(task_id)

    def get_all(self) -> dict[str, TaskResult]:
        return dict(self._results)

    def get_all_chunks(self) -> list:
        """Aggregate retrieved chunks from all retrieval task results."""
        chunks = []
        for result in self._results.values():
            if result.status == "success" and isinstance(result.data, list):
                chunks.extend(result.data)
        return chunks

    def all_done(self) -> bool:
        return all(r.status in ("success", "failed") for r in self._results.values())

    def summary(self) -> dict:
        return {
            "total": len(self._results),
            "success": sum(1 for r in self._results.values() if r.status == "success"),
            "failed": sum(1 for r in self._results.values() if r.status == "failed"),
        }
```

### [MODIFY] `app/orchestration/executor.py`

Use `ResultStore` instead of writing directly to `AgentContext`:

```python
async def _execute_task(self, task: TaskNode, result_store: ResultStore) -> Any:
    start = time.perf_counter()
    try:
        result = await tool.run(params=task.task.params, ...)
        await result_store.put(task.task.task_id, TaskResult(
            task_id=task.task.task_id,
            status="success",
            data=result,
            elapsed_ms=(time.perf_counter() - start) * 1000,
        ))
    except Exception as e:
        await result_store.put(task.task.task_id, TaskResult(
            task_id=task.task.task_id,
            status="failed",
            error=str(e),
            elapsed_ms=(time.perf_counter() - start) * 1000,
        ))
```

### Per-Task Error Handling & Retries

```python
async def _execute_with_retry(self, task, result_store, max_retries=3):
    for attempt in range(max_retries + 1):
        try:
            return await self._execute_task(task, result_store)
        except RetryableError as e:
            if attempt < max_retries:
                logger.warning(f"Retrying task {task.task.task_id} ({attempt+1}/{max_retries})")
                await asyncio.sleep(0.5 * (attempt + 1))  # exponential backoff
            else:
                raise
```

### Verification
- Two parallel retrieval tasks both write to the store safely (no data corruption)
- `result_store.summary()` shows correct counts: `{"total": 3, "success": 3, "failed": 0}`
- Linear pipeline still uses `AgentContext` directly (no changes)

---

## Step 6 — Agent-Per-Task Spawning

**Goal**: For DAG execution, create a fresh agent instance per task instead of reusing singletons. Each agent only receives the credentials and context it needs.

**Why it makes the project better**:
- **More accurate**: No state leakage between tasks — each agent starts clean
- **Smoother**: Agents are disposable — created for a task, garbage collected after

---

### [NEW] `app/orchestration/agent_spawner.py`

```python
class AgentSpawner:
    """Creates task-scoped agent instances (not singletons)."""

    def spawn(self, action: str, task_params: dict) -> BaseAgent:
        """Create a fresh agent instance scoped to a single task."""
        tool_registry = ToolRegistry()
        tool_spec = tool_registry.lookup(action, task_params.get("service", ""))

        # Create a NEW instance — not from the singleton registry
        module = importlib.import_module(tool_spec.module)
        agent_class = getattr(module, tool_spec.class_name)
        agent = agent_class()

        return agent

    def assign_credentials(self, agent, credentials: dict, service: str) -> None:
        """Inject only the credentials this agent needs."""
        # Only pass the API keys for the specific service
        scoped_creds = {k: v for k, v in credentials.items() if service in k}
        agent._credentials = scoped_creds
```

### [MODIFY] `app/orchestration/executor.py`

Use the spawner instead of the registry:

```python
async def _execute_task(self, task: TaskNode, result_store: ResultStore) -> Any:
    spawner = AgentSpawner()
    agent = spawner.spawn(task.task.action, task.task.params)
    # Agent is fresh, isolated, task-scoped
    result = await agent.execute_task(task.task.params)
    # Agent goes out of scope --> garbage collected
    return result
```

### Verification
- Two parallel agents of the same type have different `id()` values (proves non-singleton)
- After execution, agents are garbage collected (memory doesn't grow with query count)

---

## Step 7 — Session Lifecycle Manager

**Goal**: Add session tracking, cleanup, and audit logging. Each user query gets a `session_id` that tracks the full execution lifecycle.

**Why it makes the project better**:
- **Smoother**: Structured audit logs for debugging (not just scattered loguru prints)
- **More accurate**: Explicit cleanup prevents resource leaks across queries

---

### [NEW] `app/orchestration/session_manager.py`

```python
import uuid
import time
from dataclasses import dataclass, field

@dataclass
class OrchestrationSession:
    session_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    query: str = ""
    started_at: float = field(default_factory=time.time)
    ended_at: float = 0.0
    status: str = "active"    # active --> completed | failed
    tasks: list = field(default_factory=list)
    thinking_steps: list = field(default_factory=list)
    error: str = ""

class SessionManager:
    """Manages orchestration session lifecycle."""

    _sessions: dict[str, OrchestrationSession] = {}

    def create(self, query: str) -> OrchestrationSession:
        session = OrchestrationSession(query=query)
        self._sessions[session.session_id] = session
        logger.info(f"📋 Session {session.session_id} created: {query[:60]}")
        return session

    def close(self, session_id: str) -> None:
        session = self._sessions.get(session_id)
        if session:
            session.ended_at = time.time()
            session.status = "completed"
            self._log_audit(session)
            del self._sessions[session_id]  # release memory

    def _log_audit(self, session: OrchestrationSession) -> None:
        duration_ms = (session.ended_at - session.started_at) * 1000
        logger.info(
            f"📋 Session {session.session_id} completed in {duration_ms:.0f}ms | "
            f"tasks={len(session.tasks)} | status={session.status}"
        )
```

### [MODIFY] `app/services/query_service.py`

Wrap every query in a session:

```python
async def query(self, query: str, ...) -> RAGResponse:
    session_mgr = SessionManager()
    session = session_mgr.create(query)

    try:
        # ... existing pipeline ...
        response = ...
        session.status = "completed"
    except Exception as e:
        session.status = "failed"
        session.error = str(e)
        raise
    finally:
        session_mgr.close(session.session_id)

    return response
```

### Verification
- Every query logs: `Session abc12345 created` and `Session abc12345 completed in 450ms`
- Failed queries log: `Session abc12345 failed: [error message]`

---

## Complete File Map

### New Files (9 files)

| File | Step | Purpose |
|------|------|---------|
| `app/tools/tool_manifest.json` | 1 | Declarative tool catalog |
| `app/tools/tool_registry.py` | 1 | Dynamic tool resolution |
| `app/agents/intent_parser.py` | 2 | Extract action objects from prompts |
| `app/orchestration/__init__.py` | 3 | Package init |
| `app/orchestration/task_planner.py` | 3 | DAG builder + dependency resolver |
| `app/orchestration/executor.py` | 4 | Wave-based parallel execution |
| `app/orchestration/result_store.py` | 5 | Thread-safe task-keyed result store |
| `app/orchestration/agent_spawner.py` | 6 | Task-scoped agent factory |
| `app/orchestration/session_manager.py` | 7 | Session lifecycle + audit |

### Modified Files (6 files)

| File | Steps | What Changes |
|------|-------|-------------|
| `app/agents/base_agent.py` | 2 | Add `INTENT_PARSER` to `AgentRole` enum |
| `app/agents/agent_context.py` | 2 | Add `parsed_tasks`, `is_multi_task` fields |
| `app/agents/agent_registry.py` | 2 | Add lazy-load for `IntentParserAgent` |
| `app/graph/rag_graph.py` | 3, 4 | Add DAG execution path alongside linear pipeline |
| `app/services/query_service.py` | 7 | Wrap queries in session lifecycle |
| `app/agents/retrieval_agent.py` | 1 | Use ToolRegistry instead of direct import |

---

## Execution Order & Dependencies

```mermaid
graph LR
    S1["Step 1<br/>Tool Registry"]
    S2["Step 2<br/>Intent Parser"]
    S3["Step 3<br/>DAG Planner"]
    S4["Step 4<br/>Parallel Execution"]
    S5["Step 5<br/>Result Store"]
    S6["Step 6<br/>Agent Spawner"]
    S7["Step 7<br/>Session Manager"]

    S1 --> S2 --> S3 --> S4
    S4 --> S5 --> S6
    S3 --> S7
```

> [!TIP]
> **Step 7 (Session Manager) is independent** — it can be done in parallel with Steps 4–6. It only depends on Step 3 for the task list to track.

---

## Verification Plan

### After Each Step
- Run `python -m pytest tests/` — existing tests must still pass
- Run a simple RAG query (`"What is machine learning?"`) — must return the same quality answer as before
- Run `python -m app.main` — server must start without import errors

### End-to-End After All Steps
- Simple query: linear pipeline, same speed, same accuracy
- Complex multi-part query: DAG pipeline, parallel execution, wave timing visible in thinking steps
- Session logs show full audit trail with timing

---

## Open Questions

> [!IMPORTANT]
> 1. **Should the Intent Parser use an LLM call or keyword matching?** — LLM is more accurate but adds ~200ms latency. Keyword matching is free but limited. Recommendation: **hybrid** — keyword matching for simple queries (fast path), LLM for complex/ambiguous prompts.
>
> 2. **Should we add the tool manifest entries for Gmail/Drive/Slack now, or keep it RAG-only?** — The `tool_manifest.json` is extensible, but do you want to add external service tools in this round or keep it focused on the RAG pipeline?
>
> 3. **Step execution preference** — Do you want me to implement all 7 steps in one go, or step-by-step with testing between each?
