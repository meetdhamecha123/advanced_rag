"""
Intent Parser Agent — extracts structured action objects from user prompts.

Phase 1 addition. Sits BEFORE the Router in the pipeline when enabled.
Separates "what does the user want to do?" from "what kind of query is this?"

Two-path approach (hybrid fast/accurate):
  FAST PATH   — keyword matching for simple, unambiguous queries (~0ms).
  SMART PATH  — LLM-assisted parsing for complex, multi-action prompts (~200ms).

Output: a list of ParsedTask objects written to AgentContext.parsed_tasks.

Backward compatibility: for simple queries, produces exactly one ParsedTask
so the rest of the pipeline sees no change.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Optional

from loguru import logger

from app.agents.base_agent import BaseAgent, AgentRole
from app.agents.agent_context import AgentContext
from app.tools.tool_registry import ToolRegistry


# ── ParsedTask ────────────────────────────────────────────────────────────────

@dataclass
class ParsedTask:
    """
    A single user-requested action extracted from a prompt.

    Represents one atomic unit of work the system should perform.
    Multiple ParsedTasks form a dependency graph (DAG) for Phase 2.

    Examples:
        "What is machine learning?"
        → ParsedTask(action="RETRIEVE_DOCUMENTS", service="qdrant",
                     params={"query": "What is machine learning?"})

        "Show me all sales from last month"
        → ParsedTask(action="QUERY_DATABASE", service="database",
                     params={"question": "Show me all sales from last month"})

        "Compare chapter 3 and chapter 5"
        → ParsedTask(action="RETRIEVE_DOCUMENTS", ..., params={"query": "chapter 3 content"})
           ParsedTask(action="RETRIEVE_DOCUMENTS", ..., params={"query": "chapter 5 content"})
           ParsedTask(action="COMPARE", ..., depends_on=["t1", "t2"])
    """
    task_id: str = field(default_factory=lambda: f"t{uuid.uuid4().hex[:6]}")
    action: str = "RETRIEVE_DOCUMENTS"    # e.g. "RETRIEVE_DOCUMENTS", "QUERY_DATABASE", "COMPARE"
    service: str = "qdrant"              # e.g. "qdrant", "database", "cache"
    params: dict = field(default_factory=dict)
    depends_on: list[str] = field(default_factory=list)   # task_ids this needs results from

    def __repr__(self) -> str:
        return (
            f"ParsedTask(id={self.task_id!r}, action={self.action!r}, "
            f"service={self.service!r}, params={self.params})"
        )


# ── Keyword routing rules ─────────────────────────────────────────────────────

# Ordered rules: first match wins. Each rule maps keyword patterns → (action, service).
_ROUTING_RULES: list[tuple[list[str], str, str]] = [
    # Database / SQL queries
    (["database", "sql", "table", "query", "rows", "columns", "records",
      "select", "sqlite", "csv", "excel", "spreadsheet", "data from",
      "show me all", "list all", "count", "aggregate", "group by"],
     "QUERY_DATABASE", "database"),

    # Cache lookup (internal, rarely user-triggered directly)
    (["cache", "cached", "previous answer", "already answered"],
     "CACHE_LOOKUP", "cache"),

    # Web / quick search
    (["search the web", "google", "internet", "online", "real-time",
      "latest news", "current", "today"],
     "SEARCH_WEB", "web"),

    # Default: RAG document retrieval (catches most queries)
    ([], "RETRIEVE_DOCUMENTS", "qdrant"),
]

# Patterns that suggest a query is comparing / multi-part
_MULTI_PART_PATTERNS = [
    r"\band\b.{5,}\band\b",                  # "X and Y and Z"
    r"compare\s+.{3,}\s+(?:and|with|vs\.?)", # "compare X and Y"
    r"(?:chapter|section|part)\s+\d+.{3,}(?:chapter|section|part)\s+\d+",
    r"(?:first|then|after that|finally)",     # sequential intent
    r"both\s+.{3,}\s+and\b",
    r"summarize.{5,}compare",
    r"difference between",
]


# ── Agent ─────────────────────────────────────────────────────────────────────

class IntentParserAgent(BaseAgent):
    """
    Extracts structured ParsedTask objects from user prompts.

    Strategy:
      1. Try FAST PATH — keyword matching covers ~90% of queries.
      2. If multi-part patterns detected → SMART PATH using LLM.
      3. Always fall back gracefully to a single RETRIEVE_DOCUMENTS task.

    The linear pipeline is unchanged for single-task queries.
    """

    role = AgentRole.INTENT_PARSER
    name = "Intent Parser"
    icon = "🎯"

    def __init__(self):
        super().__init__()
        self._registry = ToolRegistry()

    async def execute(self, context: AgentContext) -> None:
        """Parse the user query into structured ParsedTask objects."""
        query = context.query.strip()

        # ── Fast path: keyword-based routing ─────────────────────────────
        if not self._looks_multi_part(query):
            task = self._fast_parse(query)
            context.parsed_tasks = [task]
            context.is_multi_task = False
            logger.info(
                f"🎯 IntentParser (fast): action={task.action!r} "
                f"service={task.service!r} query={query[:60]!r}"
            )
            return

        # ── Smart path: LLM-assisted parsing for complex prompts ──────────
        try:
            tasks = await self._llm_parse(query)
            context.parsed_tasks = tasks
            context.is_multi_task = len(tasks) > 1
            logger.info(
                f"🎯 IntentParser (llm): {len(tasks)} task(s) extracted "
                f"{'[MULTI-TASK]' if context.is_multi_task else ''}"
            )
        except Exception as e:
            # Fall back to fast path if LLM fails — never break the pipeline
            logger.warning(f"🎯 IntentParser: LLM parse failed ({e}), falling back to fast path")
            task = self._fast_parse(query)
            context.parsed_tasks = [task]
            context.is_multi_task = False

    # ── Fast path ─────────────────────────────────────────────────────────

    def _fast_parse(self, query: str) -> ParsedTask:
        """
        Keyword-based routing — O(n) string matching, ~0ms.

        Checks each routing rule in order; the first keyword match wins.
        Falls through to RETRIEVE_DOCUMENTS (RAG) if nothing matches.
        """
        q_lower = query.lower()

        for keywords, action, service in _ROUTING_RULES:
            if not keywords:
                # This is the default catch-all rule
                break
            if any(kw in q_lower for kw in keywords):
                return self._build_task(action, service, query)

        # Default: RAG retrieval
        return self._build_task("RETRIEVE_DOCUMENTS", "qdrant", query)

    def _build_task(self, action: str, service: str, query: str) -> ParsedTask:
        """Build a single ParsedTask for the given action/service."""
        if action == "QUERY_DATABASE":
            params = {"question": query}
        elif action == "CACHE_LOOKUP":
            params = {"query": query}
        else:
            params = {"query": query}

        return ParsedTask(action=action, service=service, params=params)

    # ── Multi-part detection ──────────────────────────────────────────────

    @staticmethod
    def _looks_multi_part(query: str) -> bool:
        """
        Heuristic check: does this query look like it needs multiple tasks?

        Returns True if any multi-part pattern is detected.
        """
        for pattern in _MULTI_PART_PATTERNS:
            if re.search(pattern, query, re.IGNORECASE):
                return True
        return False

    # ── Smart path (LLM) ─────────────────────────────────────────────────

    async def _llm_parse(self, query: str) -> list[ParsedTask]:
        """
        Use LLM to extract multiple structured tasks from a complex prompt.

        Falls back to fast-path output if the LLM response can't be parsed.
        """
        # Describe available actions/services for the LLM
        tool_list = "\n".join(
            f"  - action={s.action!r}, service={s.service!r}: {s.description}"
            for s in self._registry.list_tools()
        )

        prompt = f"""You are a task decomposer for an AI assistant. Given a user query, extract the distinct actions the user wants performed.

Available actions:
{tool_list}

User query: "{query}"

Output a JSON array of task objects. Each task must have:
  - "action": one of the action strings above
  - "service": the matching service string
  - "params": a dict with "query" or "question" key containing the relevant sub-query

Rules:
- Simple questions → 1 task.
- "Compare X and Y" → at least 2 retrieval tasks + 1 compare task.
- Only use actions from the list above.
- Return ONLY valid JSON, no markdown, no explanation.

Example output for "Compare chapter 3 and chapter 5":
[
  {{"action": "RETRIEVE_DOCUMENTS", "service": "qdrant", "params": {{"query": "chapter 3 content"}}}},
  {{"action": "RETRIEVE_DOCUMENTS", "service": "qdrant", "params": {{"query": "chapter 5 content"}}}}
]"""

        raw = await self._llm_call(
            prompt=prompt,
            system_instruction="You extract structured task lists from user prompts. Return only JSON arrays.",
            task_type="classify",
        )

        return self._parse_llm_response(raw, query)

    def _parse_llm_response(self, raw: str, original_query: str) -> list[ParsedTask]:
        """
        Parse the LLM's JSON response into ParsedTask objects.

        Falls back to a single fast-path task if the JSON is malformed.
        """
        import json

        # Strip markdown code fences if the LLM added them
        clean = re.sub(r"```(?:json)?\s*", "", raw).strip().rstrip("```").strip()

        try:
            items = json.loads(clean)
            if not isinstance(items, list):
                raise ValueError("Expected a JSON array")

            tasks = []
            for item in items:
                action = item.get("action", "RETRIEVE_DOCUMENTS")
                service = item.get("service", "qdrant")
                params = item.get("params", {"query": original_query})
                tasks.append(ParsedTask(action=action, service=service, params=params))

            return tasks if tasks else [self._fast_parse(original_query)]

        except (json.JSONDecodeError, ValueError, KeyError) as e:
            logger.warning(f"IntentParser: LLM JSON parse failed ({e}), using fast path")
            return [self._fast_parse(original_query)]

    def _get_summary(self, context: AgentContext) -> str:
        tasks = context.parsed_tasks
        if not tasks:
            return "No tasks extracted"
        if len(tasks) == 1:
            t = tasks[0]
            return f"Single task: {t.action} via {t.service}"
        return (
            f"{len(tasks)} tasks extracted "
            f"[{'MULTI-TASK' if context.is_multi_task else 'single'}]: "
            + ", ".join(f"{t.action}/{t.service}" for t in tasks)
        )
