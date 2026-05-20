"""
Result Store — thread-safe, task-keyed result store for parallel execution.

Phase 2 (Step 3). Used by WaveExecutor to collect results from concurrently
running tasks without race conditions.

Each task writes its result via `await store.put(task_id, result)`.
Downstream tasks read their dependencies via `store.get(dep_task_id)`.

The linear pipeline continues to use AgentContext directly — this store
is only used inside `_run_dag()` in RAGGraphRunner.
"""

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Optional


# ── TaskResult ────────────────────────────────────────────────────────────────

@dataclass
class TaskResult:
    """
    Result from a single executed task.

    Produced by WaveExecutor._execute_task() and stored in ResultStore.

    Attributes:
        task_id:    The ParsedTask.task_id this result belongs to.
        status:     "success" | "failed" | "retrying"
        data:       The actual result — e.g. list[RetrievedChunk] for RAG,
                    DBAgentState for database queries.
        error:      Error message if status == "failed".
        elapsed_ms: Time taken to execute this task.
        retries:    How many retry attempts were needed.
    """
    task_id: str
    status: str                  # "success" | "failed" | "retrying"
    data: Any = None
    error: Optional[str] = None
    elapsed_ms: float = 0.0
    retries: int = 0

    @property
    def succeeded(self) -> bool:
        return self.status == "success"

    @property
    def failed(self) -> bool:
        return self.status == "failed"

    def __repr__(self) -> str:
        return (
            f"TaskResult(id={self.task_id!r}, status={self.status!r}, "
            f"elapsed={self.elapsed_ms:.0f}ms, retries={self.retries})"
        )


# ── ResultStore ───────────────────────────────────────────────────────────────

class ResultStore:
    """
    Thread-safe, task-keyed result store for parallel execution.

    Concurrent tasks write their results via `await put()` (protected by
    asyncio.Lock). Reading is lock-free since the executor only reads
    a task's dependencies after those tasks are confirmed DONE.

    Usage:
        store = ResultStore()
        await store.put("t1", TaskResult(task_id="t1", status="success", data=[...]))
        result = store.get("t1")
        chunks = store.get_all_chunks()   # aggregate across all retrieval results
    """

    def __init__(self):
        self._results: dict[str, TaskResult] = {}
        self._lock = asyncio.Lock()
        self._created_at: float = time.perf_counter()

    # ── Write ─────────────────────────────────────────────────────────────

    async def put(self, task_id: str, result: TaskResult) -> None:
        """Store a task result (thread-safe write)."""
        async with self._lock:
            self._results[task_id] = result

    # ── Read (lock-free — safe after task completion) ─────────────────────

    def get(self, task_id: str) -> Optional[TaskResult]:
        """Get a single task result by task_id. Returns None if not found."""
        return self._results.get(task_id)

    def get_data(self, task_id: str) -> Any:
        """Shortcut — get just the .data from a result."""
        result = self._results.get(task_id)
        return result.data if result else None

    def get_all(self) -> dict[str, TaskResult]:
        """Return a snapshot of all results."""
        return dict(self._results)

    def get_all_chunks(self) -> list:
        """
        Aggregate retrieved document chunks from all successful retrieval tasks.

        Used to merge parallel RAG retrieval results back into AgentContext
        before synthesis.

        Returns:
            Flat list of RetrievedChunk objects from all tasks whose data is
            a list (i.e. retrieval results).
        """
        chunks = []
        for result in self._results.values():
            if result.succeeded and isinstance(result.data, list):
                chunks.extend(result.data)
        return chunks

    def get_db_results(self) -> list:
        """
        Collect database query results (DBAgentState objects) from all tasks.

        Returns list of DBAgentState where .answer is populated.
        """
        db_results = []
        for result in self._results.values():
            if result.succeeded and result.data is not None:
                # DBAgentState has an .answer attribute
                if hasattr(result.data, "answer"):
                    db_results.append(result.data)
        return db_results

    # ── Status ────────────────────────────────────────────────────────────

    def all_done(self) -> bool:
        """True when every stored result is terminal (success or failed)."""
        return all(r.status in ("success", "failed") for r in self._results.values())

    def has_failures(self) -> bool:
        """True if any task failed."""
        return any(r.failed for r in self._results.values())

    def summary(self) -> dict:
        """Quick summary for logging / thinking steps."""
        total = len(self._results)
        success = sum(1 for r in self._results.values() if r.succeeded)
        failed = total - success
        elapsed = (time.perf_counter() - self._created_at) * 1000
        return {
            "total": total,
            "success": success,
            "failed": failed,
            "elapsed_ms": round(elapsed, 1),
        }
