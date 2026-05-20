"""
DAG Task Planner — builds a dependency graph from ParsedTask objects
and groups them into parallel execution waves.

Phase 2 (Step 3).

Key classes:
  TaskNode    — a ParsedTask + its DAG metadata (status, dependencies, results)
  TaskGraph   — the full DAG with dependency tracking helpers
  TaskPlanner — builds + validates a TaskGraph from a list of ParsedTasks

Execution model:
  Wave 0: all tasks with no dependencies       → run concurrently
  Wave 1: tasks whose deps are in Wave 0       → run concurrently
  Wave N: tasks whose deps are all in Wave N-1 → run concurrently

This is a simple topological sort by dependency level.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

from loguru import logger

from app.agents.intent_parser import ParsedTask


# ── Task Status ───────────────────────────────────────────────────────────────

class TaskStatus:
    PENDING = "PENDING"    # waiting for dependencies
    READY   = "READY"      # all deps done, ready to execute
    RUNNING = "RUNNING"    # currently executing
    DONE    = "DONE"       # completed successfully
    FAILED  = "FAILED"     # execution failed (after retries)


# ── TaskNode ──────────────────────────────────────────────────────────────────

@dataclass
class TaskNode:
    """
    A ParsedTask + DAG execution metadata.

    The TaskPlanner wraps each ParsedTask in a TaskNode and computes
    which other tasks it blocks (reverse of depends_on).
    """
    task: ParsedTask
    status: str = TaskStatus.PENDING
    result: Any = None
    error: Optional[str] = None

    # Populated by TaskPlanner.build_graph()
    depends_on: list[str] = field(default_factory=list)   # task_ids I need
    blocks: list[str] = field(default_factory=list)        # task_ids that need me
    wave: int = 0                                          # which wave I belong to
    priority: int = 0                                      # higher = run first in wave

    @property
    def task_id(self) -> str:
        return self.task.task_id

    @property
    def is_ready(self) -> bool:
        return self.status == TaskStatus.READY

    @property
    def is_done(self) -> bool:
        return self.status == TaskStatus.DONE

    @property
    def is_terminal(self) -> bool:
        return self.status in (TaskStatus.DONE, TaskStatus.FAILED)

    def __repr__(self) -> str:
        return (
            f"TaskNode(id={self.task_id!r}, action={self.task.action!r}, "
            f"wave={self.wave}, status={self.status!r})"
        )


# ── TaskGraph ─────────────────────────────────────────────────────────────────

class TaskGraph:
    """
    DAG of TaskNodes with dependency tracking and wave scheduling.

    Built by TaskPlanner.build_graph(). Used by WaveExecutor to drive
    parallel execution wave by wave.
    """

    def __init__(self, nodes: dict[str, TaskNode]):
        self.nodes = nodes
        self._built_at = time.perf_counter()

    # ── Dependency tracking ───────────────────────────────────────────────

    def get_ready_tasks(self) -> list[TaskNode]:
        """
        Return all PENDING tasks whose dependencies are all DONE.

        These are safe to start immediately.
        """
        ready = []
        for node in self.nodes.values():
            if node.status != TaskStatus.PENDING:
                continue
            deps_done = all(
                self.nodes[dep_id].is_done
                for dep_id in node.depends_on
                if dep_id in self.nodes
            )
            if deps_done:
                ready.append(node)
        return ready

    def mark_ready(self, task_id: str) -> None:
        """Transition a task from PENDING → READY."""
        if task_id in self.nodes:
            self.nodes[task_id].status = TaskStatus.READY

    def mark_running(self, task_id: str) -> None:
        """Transition a task to RUNNING."""
        if task_id in self.nodes:
            self.nodes[task_id].status = TaskStatus.RUNNING

    def mark_done(self, task_id: str, result: Any) -> list[TaskNode]:
        """
        Mark a task DONE and return any tasks that are now unblocked.

        Args:
            task_id: The completed task.
            result:  The task's result data.

        Returns:
            List of TaskNodes that became newly READY.
        """
        node = self.nodes.get(task_id)
        if not node:
            return []

        node.status = TaskStatus.DONE
        node.result = result

        # Check which tasks were waiting on this one
        newly_ready = []
        for blocked_id in node.blocks:
            blocked = self.nodes.get(blocked_id)
            if not blocked:
                continue
            if blocked.status == TaskStatus.PENDING:
                # Check if ALL its deps are now done
                all_deps_done = all(
                    self.nodes[dep].is_done
                    for dep in blocked.depends_on
                    if dep in self.nodes
                )
                if all_deps_done:
                    blocked.status = TaskStatus.READY
                    newly_ready.append(blocked)

        return newly_ready

    def mark_failed(self, task_id: str, error: str) -> None:
        """Mark a task as FAILED."""
        node = self.nodes.get(task_id)
        if node:
            node.status = TaskStatus.FAILED
            node.error = str(error)
            logger.warning(f"TaskGraph: task {task_id!r} FAILED: {error}")

    # ── Wave scheduling ───────────────────────────────────────────────────

    def get_waves(self) -> list[list[TaskNode]]:
        """
        Group tasks into execution waves via topological sort.

        Wave 0 = tasks with no dependencies.
        Wave N = tasks whose all dependencies are in waves < N.

        Returns:
            List of waves, each wave is a list of TaskNodes.
            Tasks within a wave can execute concurrently.
        """
        if not self.nodes:
            return []

        # Assign wave numbers
        wave_map: dict[str, int] = {}
        changed = True
        for node in self.nodes.values():
            wave_map[node.task_id] = 0  # start everyone at wave 0

        while changed:
            changed = False
            for node in self.nodes.values():
                if not node.depends_on:
                    continue
                max_dep_wave = max(
                    wave_map.get(dep, 0)
                    for dep in node.depends_on
                    if dep in self.nodes
                )
                new_wave = max_dep_wave + 1
                if wave_map[node.task_id] < new_wave:
                    wave_map[node.task_id] = new_wave
                    changed = True

        # Update wave on nodes
        for node in self.nodes.values():
            node.wave = wave_map[node.task_id]

        # Group into waves
        max_wave = max(wave_map.values()) if wave_map else 0
        waves: list[list[TaskNode]] = [[] for _ in range(max_wave + 1)]
        for node in self.nodes.values():
            waves[node.wave].append(node)

        # Sort each wave by priority (desc)
        for wave in waves:
            wave.sort(key=lambda n: n.priority, reverse=True)

        return [w for w in waves if w]  # drop empty waves

    # ── Status helpers ────────────────────────────────────────────────────

    def all_terminal(self) -> bool:
        """True when every task is DONE or FAILED."""
        return all(n.is_terminal for n in self.nodes.values())

    def has_failures(self) -> bool:
        return any(n.status == TaskStatus.FAILED for n in self.nodes.values())

    def summary(self) -> str:
        counts = {s: 0 for s in (TaskStatus.PENDING, TaskStatus.READY,
                                   TaskStatus.RUNNING, TaskStatus.DONE, TaskStatus.FAILED)}
        for node in self.nodes.values():
            counts[node.status] = counts.get(node.status, 0) + 1
        return (
            f"TaskGraph({len(self.nodes)} tasks): "
            + " | ".join(f"{k}={v}" for k, v in counts.items() if v > 0)
        )


# ── TaskPlanner ───────────────────────────────────────────────────────────────

class TaskPlanner:
    """
    Builds a TaskGraph from a list of ParsedTasks.

    Steps:
      1. build_graph()   — wrap each ParsedTask in a TaskNode
      2. _fill_blocks()  — compute the reverse edges (which tasks each node blocks)
      3. _assign_priority() — tasks that block more others get higher priority
    """

    def build_graph(self, tasks: list[ParsedTask]) -> TaskGraph:
        """
        Build a DAG from a list of ParsedTasks.

        Args:
            tasks: Output from IntentParserAgent — list of ParsedTask objects.

        Returns:
            TaskGraph ready for WaveExecutor.
        """
        if not tasks:
            logger.warning("TaskPlanner: empty task list")
            return TaskGraph({})

        # Wrap each ParsedTask in a TaskNode
        nodes: dict[str, TaskNode] = {}
        for task in tasks:
            node = TaskNode(
                task=task,
                depends_on=list(task.depends_on),
            )
            nodes[task.task_id] = node

        graph = TaskGraph(nodes)

        # Fill reverse edges and assign priorities
        self._fill_blocks(graph)
        self._assign_priority(graph)

        # Log the wave structure
        waves = graph.get_waves()
        for i, wave in enumerate(waves):
            wave_desc = ", ".join(
                f"{n.task_id}({n.task.action})" for n in wave
            )
            logger.info(f"📋 TaskPlanner Wave {i}: [{wave_desc}]")

        return graph

    def _fill_blocks(self, graph: TaskGraph) -> None:
        """
        Compute `blocks` for each node — the reverse of `depends_on`.

        If task B depends on task A, then A.blocks contains B's task_id.
        """
        for node in graph.nodes.values():
            node.blocks = []  # reset

        for node in graph.nodes.values():
            for dep_id in node.depends_on:
                dep_node = graph.nodes.get(dep_id)
                if dep_node and node.task_id not in dep_node.blocks:
                    dep_node.blocks.append(node.task_id)

    def _assign_priority(self, graph: TaskGraph) -> None:
        """
        Assign priority scores — nodes that block more tasks get higher priority.

        This makes the executor schedule "critical path" tasks first within a wave,
        minimizing total wait time.
        """
        for node in graph.nodes.values():
            # Count total tasks transitively blocked (simple: just direct blocks)
            node.priority = len(node.blocks)
