"""
Orchestration package — DAG-based parallel task execution engine.

Phase 2 addition. Sits above the existing linear RAG pipeline.

Components:
  task_planner.py  — TaskNode, TaskGraph, TaskPlanner  (Step 3)
  result_store.py  — TaskResult, ResultStore           (Step 3)
  executor.py      — WaveExecutor (asyncio.gather)     (Step 4)
"""
