"""
Orchestration Metrics — lightweight in-process counter store.

Phase 4 (Step 8). No new dependencies — pure Python + threading.Lock.

Records:
  - Per-query counters (total, DAG vs linear)
  - Per-task counters (total, failures)
  - Per-wave latency samples (for p50/p95 reporting)
  - Per-tool call and error counts

All counters are kept in memory (reset on restart). For persistent metrics,
write the snapshot to a time-series DB — but that's out of scope here.

Usage:
    metrics = OrchestrationMetrics.get_instance()
    metrics.record_query(is_dag=True, task_count=3)
    metrics.record_task(tool_id="rag_retrieval", elapsed_ms=105.0, failed=False)
    metrics.record_wave(wave_index=0, elapsed_ms=105.0, task_count=2)
    snapshot = metrics.snapshot()
"""

import threading
import time
from typing import Optional


class OrchestrationMetrics:
    """
    Thread-safe in-process metric counters for the orchestration layer.

    Singleton: use OrchestrationMetrics.get_instance().
    All public mutator methods acquire a lock — safe to call from async contexts
    (these are non-blocking CPU operations, so the GIL is acceptable here).
    """

    _instance: Optional["OrchestrationMetrics"] = None
    _instance_lock = threading.Lock()

    def __init__(self):
        self._lock = threading.Lock()
        self._started_at = time.time()

        # Query counters
        self.queries_total: int = 0
        self.queries_dag: int = 0
        self.queries_linear: int = 0
        self.queries_failed: int = 0

        # Task counters
        self.tasks_total: int = 0
        self.tasks_failed: int = 0

        # Wave latency samples (ms) — last 1000 entries, FIFO
        self._wave_latencies: list[float] = []
        self._MAX_SAMPLES = 1000

        # Per-tool counters
        self.tool_call_counts: dict[str, int] = {}
        self.tool_error_counts: dict[str, int] = {}

    # ── Singleton ─────────────────────────────────────────────────────────

    @classmethod
    def get_instance(cls) -> "OrchestrationMetrics":
        """Get the shared metrics instance (thread-safe)."""
        if cls._instance is None:
            with cls._instance_lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    # ── Mutators (called from query pipeline) ─────────────────────────────

    def record_query(self, is_dag: bool, task_count: int = 0, failed: bool = False) -> None:
        """Record a completed query."""
        with self._lock:
            self.queries_total += 1
            if failed:
                self.queries_failed += 1
            if is_dag:
                self.queries_dag += 1
            else:
                self.queries_linear += 1

    def record_task(self, tool_id: str, elapsed_ms: float, failed: bool = False) -> None:
        """Record a completed task execution."""
        with self._lock:
            self.tasks_total += 1
            if failed:
                self.tasks_failed += 1

            self.tool_call_counts[tool_id] = self.tool_call_counts.get(tool_id, 0) + 1
            if failed:
                self.tool_error_counts[tool_id] = self.tool_error_counts.get(tool_id, 0) + 1

    def record_wave(self, wave_index: int, elapsed_ms: float, task_count: int) -> None:
        """Record a completed execution wave's latency."""
        with self._lock:
            self._wave_latencies.append(elapsed_ms)
            if len(self._wave_latencies) > self._MAX_SAMPLES:
                self._wave_latencies.pop(0)  # evict oldest

    # ── Readers (called from stats endpoint) ──────────────────────────────

    def snapshot(self) -> dict:
        """
        Return a complete metrics snapshot as a JSON-serializable dict.

        Computes p50 and p95 wave latency on demand (not stored).
        """
        with self._lock:
            latencies = list(self._wave_latencies)
            tool_calls = dict(self.tool_call_counts)
            tool_errors = dict(self.tool_error_counts)

            return {
                "uptime_seconds": round(time.time() - self._started_at, 1),
                "queries": {
                    "total": self.queries_total,
                    "dag": self.queries_dag,
                    "linear": self.queries_linear,
                    "failed": self.queries_failed,
                    "dag_pct": round(
                        (self.queries_dag / self.queries_total * 100)
                        if self.queries_total else 0,
                        1
                    ),
                },
                "tasks": {
                    "total": self.tasks_total,
                    "failed": self.tasks_failed,
                    "success_rate_pct": round(
                        ((self.tasks_total - self.tasks_failed) / self.tasks_total * 100)
                        if self.tasks_total else 100.0,
                        1
                    ),
                },
                "wave_latency_ms": self._percentiles(latencies),
                "tools": {
                    tool_id: {
                        "calls": tool_calls.get(tool_id, 0),
                        "errors": tool_errors.get(tool_id, 0),
                        "error_rate_pct": round(
                            (tool_errors.get(tool_id, 0) / tool_calls[tool_id] * 100)
                            if tool_calls.get(tool_id, 0) else 0,
                            1
                        ),
                    }
                    for tool_id in tool_calls
                },
            }

    @staticmethod
    def _percentiles(values: list[float]) -> dict:
        """Compute p50, p95, min, max, mean for a list of floats."""
        if not values:
            return {"p50": 0, "p95": 0, "min": 0, "max": 0, "mean": 0, "samples": 0}
        sorted_vals = sorted(values)
        n = len(sorted_vals)

        def _p(pct: float) -> float:
            idx = int(n * pct / 100)
            return round(sorted_vals[min(idx, n - 1)], 1)

        return {
            "p50": _p(50),
            "p95": _p(95),
            "min": round(sorted_vals[0], 1),
            "max": round(sorted_vals[-1], 1),
            "mean": round(sum(values) / n, 1),
            "samples": n,
        }
