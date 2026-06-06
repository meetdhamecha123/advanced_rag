"""
Wave Executor — parallel task execution engine using asyncio.gather().

Phase 2 (Step 4) + Phase 4 (Step 9 hardening).

Drives the DAG wave by wave:
  Wave 0: all independent tasks start concurrently → asyncio.gather()
  Wave 1: tasks unblocked by wave 0 → asyncio.gather()
  ...

Each task is executed by resolving its tool from the ToolRegistry and
calling the tool's entry method with the task params + any dependency
results injected from the ResultStore.

Error handling:
  - Retryable errors (network, timeout) → exponential backoff, max 3 retries
  - Fatal errors → task marked FAILED, pipeline continues with partial results

Usage (from RAGGraphRunner._run_dag):
    executor = WaveExecutor()
    store = ResultStore()
    await executor.execute_graph(graph, store, context)
"""

import asyncio
import time
from typing import Any

from loguru import logger

from app.orchestration.task_planner import TaskGraph, TaskNode, TaskStatus
from app.orchestration.result_store import ResultStore, TaskResult
from app.tools.tool_registry import ToolRegistry
from app.agents.agent_context import AgentContext
from app.orchestration.metrics import OrchestrationMetrics


# ── Retryable error marker ────────────────────────────────────────────────────

class RetryableError(Exception):
    """Raise this inside a tool to signal the executor should retry."""


# ── Wave Executor ─────────────────────────────────────────────────────────────

class WaveExecutor:
    """
    Executes a TaskGraph wave by wave with parallel fan-out per wave.

    For each wave: asyncio.gather(*[_execute_task(node) for node in wave])
    The next wave starts only after ALL tasks in the current wave are terminal.

    This means:
      - Independent tasks (wave 0) all start simultaneously → latency = max(tasks)
      - Dependent tasks (wave 1+) start as soon as their deps complete
    """

    MAX_RETRIES = 3
    RETRY_BASE_SLEEP = 0.4   # seconds (multiplied by attempt number)
    CIRCUIT_BREAKER_THRESHOLD = 3  # consecutive failures before circuit opens
    DEFAULT_TIMEOUT_S = 30.0       # fallback if no timeout in tool spec

    # Class-level circuit breaker state — shared across all instances so
    # failure tracking persists across queries (a new WaveExecutor is
    # created per query by RAGGraphRunner._run_dag).
    _consecutive_failures: dict[str, int] = {}

    def __init__(self):
        self._registry = ToolRegistry()

    # ── Public: execute the full DAG ─────────────────────────────────────

    async def execute_graph(
        self,
        graph: TaskGraph,
        result_store: ResultStore,
        context: AgentContext,
    ) -> ResultStore:
        """
        Execute the full DAG wave by wave.

        Adds a thinking step to context for each wave showing
        task count and elapsed time (visible in the UI).

        Args:
            graph:        Built by TaskPlanner.build_graph().
            result_store: Shared result store for this execution.
            context:      AgentContext — used to add thinking steps for the UI.

        Returns:
            The same result_store, now populated with all task results.
        """
        waves = graph.get_waves()

        if not waves:
            logger.warning("WaveExecutor: no waves to execute")
            return result_store

        total_start = time.perf_counter()
        logger.info(f"⚡ WaveExecutor: {len(waves)} wave(s), {len(graph.nodes)} total tasks")

        for i, wave in enumerate(waves):
            wave_start = time.perf_counter()
            task_labels = [f"{n.task_id}({n.task.action})" for n in wave]
            logger.info(f"⚡ Wave {i+1}/{len(waves)}: starting {task_labels}")

            # Add "starting wave" thinking step
            context.add_thinking_step(
                agent="orchestrator",
                step=f"Wave {i+1}: running {len(wave)} task(s) in parallel — {', '.join(task_labels)}",
                icon="⚡",
            )

            # Mark all tasks in this wave as RUNNING
            for node in wave:
                graph.mark_running(node.task_id)

            # Execute all tasks in this wave concurrently
            coros = [
                self._execute_with_retry(node, result_store, context)
                for node in wave
            ]
            await asyncio.gather(*coros, return_exceptions=True)

            # Mark tasks DONE/FAILED based on store results
            for node in wave:
                task_result = result_store.get(node.task_id)
                if task_result:
                    if task_result.succeeded:
                        graph.mark_done(node.task_id, task_result.data)
                    else:
                        graph.mark_failed(node.task_id, task_result.error or "unknown")

            wave_ms = (time.perf_counter() - wave_start) * 1000
            summary = result_store.summary()
            logger.info(
                f"⚡ Wave {i+1} done in {wave_ms:.0f}ms — "
                f"success={summary['success']} failed={summary['failed']}"
            )

            # Record wave latency in metrics
            OrchestrationMetrics.get_instance().record_wave(
                wave_index=i, elapsed_ms=wave_ms, task_count=len(wave)
            )

            # Add wave completion thinking step
            context.add_thinking_step(
                agent="orchestrator",
                step=(
                    f"Wave {i+1} complete in {wave_ms:.0f}ms — "
                    f"{summary['success']}/{len(wave)} tasks succeeded"
                ),
                icon="✅" if summary["failed"] == 0 else "⚠️",
                elapsed_ms=round(wave_ms, 1),
            )

        total_ms = (time.perf_counter() - total_start) * 1000
        final = result_store.summary()
        logger.info(
            f"⚡ DAG complete in {total_ms:.0f}ms — "
            f"success={final['success']} failed={final['failed']}"
        )
        return result_store

    # ── Retry wrapper ─────────────────────────────────────────────────────

    async def _execute_with_retry(
        self,
        node: TaskNode,
        result_store: ResultStore,
        context: AgentContext,
    ) -> None:
        """
        Execute a task with exponential-backoff retry on RetryableError.

        Checks the circuit breaker BEFORE attempting execution. If the
        circuit is open (too many consecutive failures for this tool),
        the task is immediately failed without calling the tool.

        Writes a TaskResult to result_store regardless of success/failure.
        Never raises — all errors are captured in the TaskResult.
        """
        # ── Circuit breaker check ───────────────────────────────────────
        if self._is_circuit_open(node.task):
            logger.warning(
                f"🔴 Skipping task {node.task_id!r} ({node.task.action}/{node.task.service}) "
                f"— circuit breaker OPEN"
            )
            context.add_thinking_step(
                agent="orchestrator",
                step=f"Task {node.task_id} skipped — circuit breaker open (too many failures)",
                icon="🔴",
            )
            await result_store.put(node.task_id, TaskResult(
                task_id=node.task_id,
                status="failed",
                error="Circuit breaker open — too many consecutive failures for this tool",
            ))
            return

        # ── Retry loop ───────────────────────────────────────────────
        for attempt in range(self.MAX_RETRIES + 1):
            try:
                result = await self._execute_task(node, result_store)
                await result_store.put(node.task_id, result)
                return
            except RetryableError as e:
                self._record_failure(node.task)
                if attempt < self.MAX_RETRIES:
                    sleep_s = self.RETRY_BASE_SLEEP * (attempt + 1)
                    logger.warning(
                        f"⚡ Task {node.task_id!r} retryable error "
                        f"(attempt {attempt+1}/{self.MAX_RETRIES}): {e} — "
                        f"retrying in {sleep_s:.1f}s"
                    )
                    context.add_thinking_step(
                        agent="orchestrator",
                        step=f"Task {node.task_id} retry {attempt+1}/{self.MAX_RETRIES}: {str(e)[:60]}",
                        icon="🔄",
                    )
                    await asyncio.sleep(sleep_s)
                else:
                    # Exhausted retries — store failure
                    await result_store.put(node.task_id, TaskResult(
                        task_id=node.task_id,
                        status="failed",
                        error=f"Exhausted {self.MAX_RETRIES} retries: {e}",
                    ))
            except Exception as e:
                # Non-retryable — fail immediately and record for circuit breaker
                logger.error(f"⚡ Task {node.task_id!r} fatal error: {e}")
                self._record_failure(node.task)
                await result_store.put(node.task_id, TaskResult(
                    task_id=node.task_id,
                    status="failed",
                    error=str(e),
                ))
                return

    # ── Single task execution ─────────────────────────────────────────────

    async def _execute_task(
        self,
        node: TaskNode,
        result_store: ResultStore,
    ) -> TaskResult:
        """
        Execute one task: resolve tool from registry, inject deps, call it.

        Args:
            node:         TaskNode to execute.
            result_store: Used to read dependency results.

        Returns:
            TaskResult with status="success" and .data set.

        Raises:
            RetryableError: For transient failures (caller will retry).
            Exception:      For fatal failures (caller marks task FAILED).
        """
        start = time.perf_counter()
        task = node.task

        # Resolve the tool dynamically from the registry
        try:
            tool = self._registry.resolve(task.action, task.service)
        except KeyError as e:
            raise Exception(f"No tool registered for {task.action}/{task.service}: {e}")

        # Build params — inject dependency results where needed
        params = dict(task.params)
        if node.depends_on:
            deps: dict[str, Any] = {}
            for dep_id in node.depends_on:
                dep_result = result_store.get(dep_id)
                if dep_result and dep_result.succeeded:
                    deps[dep_id] = dep_result.data
            if deps:
                params["_dependencies"] = deps

        # Call the tool's entry method WITH timeout enforcement
        timeout_s = self._get_timeout(task)
        try:
            data = await asyncio.wait_for(
                self._call_tool(tool, task.action, params),
                timeout=timeout_s,
            )
        except asyncio.TimeoutError:
            elapsed_ms = (time.perf_counter() - start) * 1000
            self._record_failure(task)
            raise Exception(
                f"Task {node.task_id} timed out after {timeout_s:.1f}s "
                f"({task.action}/{task.service})"
            )

        elapsed_ms = (time.perf_counter() - start) * 1000
        logger.info(
            f"⚡ Task {node.task_id!r} ({task.action}/{task.service}) "
            f"completed in {elapsed_ms:.0f}ms"
        )

        # Record task metrics
        try:
            spec = self._registry.lookup(task.action, task.service)
            tool_id = spec.tool_id
        except KeyError:
            tool_id = f"{task.action}/{task.service}"
        OrchestrationMetrics.get_instance().record_task(
            tool_id=tool_id, elapsed_ms=elapsed_ms, failed=False
        )

        # Reset circuit breaker on success
        self._consecutive_failures.pop(tool_id, None)

        return TaskResult(
            task_id=node.task_id,
            status="success",
            data=data,
            elapsed_ms=elapsed_ms,
        )

    async def _call_tool(self, tool: Any, action: str, params: dict) -> Any:
        """
        Call the appropriate method on a tool based on its action type.

        Each tool type has a different primary method name.
        """
        action_upper = action.upper()

        if action_upper == "RETRIEVE_DOCUMENTS":
            # RetrievalTool.search(query, top_k, document_ids, ...)
            return await tool.search(
                query=params.get("query", ""),
                top_k=params.get("top_k", 10),
                document_ids=params.get("document_ids"),
                use_page_index=params.get("use_page_index", True),
                use_reranker=params.get("use_reranker", True),
                use_query_expansion=params.get("use_query_expansion", False),
            )

        elif action_upper == "QUERY_DATABASE":
            # DBTool.query(question, connection_ids, ...)
            return await tool.query(
                question=params.get("question", params.get("query", "")),
                connection_ids=params.get("connection_ids"),
            )

        elif action_upper == "CACHE_LOOKUP":
            # CacheTool.lookup(query, document_ids)
            return await tool.lookup(
                query=params.get("query", ""),
                document_ids=params.get("document_ids"),
            )

        elif action_upper == "SEARCH_WEB":
            # SearchTool.quick_search(query, top_k)
            return await tool.quick_search(
                query=params.get("query", ""),
                top_k=params.get("top_k", 5),
                document_ids=params.get("document_ids"),
            )

        else:
            # Unknown action — try a generic `run` method if it exists
            if hasattr(tool, "run"):
                return await tool.run(**params)
            raise Exception(f"Unknown action {action!r} and tool has no .run() method")

    # ── Step 9: Hardening helpers ─────────────────────────────────────────

    def _get_timeout(self, task) -> float:
        """
        Get the timeout (in seconds) for a task from its tool spec.

        Falls back to DEFAULT_TIMEOUT_S if the tool spec can't be found.
        """
        try:
            spec = self._registry.lookup(task.action, task.service)
            return spec.timeout_ms / 1000.0
        except KeyError:
            return self.DEFAULT_TIMEOUT_S

    def _record_failure(self, task) -> None:
        """
        Record a failure for circuit breaker tracking + metrics.

        Increments consecutive failure count for the tool_id.
        """
        try:
            spec = self._registry.lookup(task.action, task.service)
            tool_id = spec.tool_id
        except KeyError:
            tool_id = f"{task.action}/{task.service}"

        count = self._consecutive_failures.get(tool_id, 0) + 1
        self._consecutive_failures[tool_id] = count

        OrchestrationMetrics.get_instance().record_task(
            tool_id=tool_id, elapsed_ms=0, failed=True
        )

        if count >= self.CIRCUIT_BREAKER_THRESHOLD:
            logger.warning(
                f"🔴 Circuit breaker OPEN for {tool_id!r} "
                f"({count} consecutive failures)"
            )

    def _is_circuit_open(self, task) -> bool:
        """
        Check if the circuit breaker is open for a task's tool.

        Returns True if the tool has hit CIRCUIT_BREAKER_THRESHOLD
        consecutive failures — the task should be skipped.
        """
        try:
            spec = self._registry.lookup(task.action, task.service)
            tool_id = spec.tool_id
        except KeyError:
            tool_id = f"{task.action}/{task.service}"

        count = self._consecutive_failures.get(tool_id, 0)
        return count >= self.CIRCUIT_BREAKER_THRESHOLD
