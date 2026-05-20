"""
Tool Registry — dynamic tool resolution from tool_manifest.json.

Replaces hardcoded tool imports inside agents. Tools are declared in
tool_manifest.json and resolved dynamically at runtime.

Usage:
    registry = ToolRegistry()
    tool = registry.resolve("RETRIEVE_DOCUMENTS", "qdrant")
    results = await tool.search(query="machine learning", top_k=10)

    # List all registered tools
    for spec in registry.list_tools():
        print(spec.tool_id, spec.action, spec.service)

    # Find best tool by keyword matching
    spec = registry.lookup("QUERY_DATABASE", "database")
"""

import importlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Any

from loguru import logger


# ── Tool Spec ────────────────────────────────────────────────────────────────

@dataclass
class ToolSpec:
    """
    Parsed entry from tool_manifest.json.

    Represents a single registered tool with its routing metadata,
    module path, and configuration.
    """
    tool_id: str
    action: str
    service: str
    description: str
    module: str
    class_name: str
    entry_method: str
    tags: list[str]
    auth_required: bool
    timeout_ms: int

    def matches_action(self, action: str) -> bool:
        """Case-insensitive action match."""
        return self.action.upper() == action.upper()

    def matches_service(self, service: str) -> bool:
        """Case-insensitive service match."""
        return self.service.lower() == service.lower()

    def __repr__(self) -> str:
        return f"ToolSpec(id={self.tool_id!r}, action={self.action!r}, service={self.service!r})"


# ── Tool Registry ────────────────────────────────────────────────────────────

_MANIFEST_PATH = Path(__file__).parent / "tool_manifest.json"


class ToolRegistry:
    """
    Dynamic tool resolution — replaces hardcoded tool imports in agents.

    Loads tool_manifest.json once and provides:
      - lookup(action, service)   → ToolSpec (metadata only, no instantiation)
      - resolve(action, service)  → instantiated tool object, ready to call
      - list_tools()              → all registered ToolSpecs
      - score_match(keywords, spec) → float relevance score for routing

    Thread-safe: the manifest is loaded once at __init__ and never mutated.
    """

    def __init__(self, manifest_path: Optional[Path] = None):
        path = manifest_path or _MANIFEST_PATH
        self._specs: list[ToolSpec] = self._load_manifest(path)
        logger.debug(f"ToolRegistry: loaded {len(self._specs)} tools from {path.name}")

    # ── Public API ────────────────────────────────────────────────────────

    def lookup(self, action: str, service: str) -> ToolSpec:
        """
        Find a ToolSpec by action + service.

        Args:
            action:  e.g. "RETRIEVE_DOCUMENTS", "QUERY_DATABASE"
            service: e.g. "qdrant", "database", "cache"

        Returns:
            Matching ToolSpec.

        Raises:
            KeyError: If no tool matches.
        """
        for spec in self._specs:
            if spec.matches_action(action) and spec.matches_service(service):
                return spec

        available = [(s.action, s.service) for s in self._specs]
        raise KeyError(
            f"No tool found for action={action!r}, service={service!r}. "
            f"Available: {available}"
        )

    def resolve(self, action: str, service: str) -> Any:
        """
        Lookup + instantiate the tool class.

        Dynamically imports the module and returns a fresh tool instance.
        Each call returns a NEW instance (not cached) for isolation.

        Args:
            action:  Tool action identifier.
            service: Service the tool operates on.

        Returns:
            Instantiated tool object (e.g. RetrievalTool, DBTool).

        Raises:
            KeyError:         If no spec matches.
            ImportError:      If the module can't be imported.
            AttributeError:   If the class doesn't exist in the module.
        """
        spec = self.lookup(action, service)
        return self._instantiate(spec)

    def resolve_by_id(self, tool_id: str) -> Any:
        """
        Resolve a tool directly by its tool_id.

        Args:
            tool_id: e.g. "rag_retrieval", "nl_database_query"

        Returns:
            Instantiated tool object.
        """
        spec = self.get_by_id(tool_id)
        return self._instantiate(spec)

    def get_by_id(self, tool_id: str) -> ToolSpec:
        """Get ToolSpec by its unique tool_id."""
        for spec in self._specs:
            if spec.tool_id == tool_id:
                return spec
        raise KeyError(f"No tool with tool_id={tool_id!r}")

    def list_tools(self) -> list[ToolSpec]:
        """Return all registered tool specs."""
        return list(self._specs)

    def score_match(self, task_keywords: list[str], spec: ToolSpec) -> float:
        """
        Score how well a tool matches a set of task keywords.

        Used by the IntentParser to find the best tool for a task
        when the action/service isn't explicitly known.

        Scoring:
          - Each keyword that appears in spec.tags counts +1.0
          - Each keyword that appears in spec.description counts +0.5
          - Normalized to [0.0, 1.0] by dividing by keyword count.

        Args:
            task_keywords: Words extracted from the user prompt.
            spec:          Tool to score.

        Returns:
            Float in [0.0, 1.0]. Higher = better match.
        """
        if not task_keywords:
            return 0.0

        score = 0.0
        desc_lower = spec.description.lower()

        for kw in task_keywords:
            kw_lower = kw.lower()
            if kw_lower in spec.tags:
                score += 1.0
            elif kw_lower in desc_lower:
                score += 0.5

        return min(score / len(task_keywords), 1.0)

    def find_best(self, task_keywords: list[str]) -> Optional[ToolSpec]:
        """
        Find the best matching tool for a set of keywords.

        Used as a fallback when action/service aren't known.

        Returns:
            Best matching ToolSpec, or None if no tool scores > 0.
        """
        scored = [
            (self.score_match(task_keywords, spec), spec)
            for spec in self._specs
        ]
        scored.sort(key=lambda x: x[0], reverse=True)

        # Early return when no tools are registered — best_spec stays ToolSpec below
        if not scored:
            return None

        best_score, best_spec = scored[0]   # always a (float, ToolSpec) now
        if best_score > 0.0:
            logger.debug(
                f"ToolRegistry.find_best: {best_spec.tool_id!r} "
                f"(score={best_score:.2f}) for keywords={task_keywords}"
            )
            return best_spec
        return None

    def validate_access(self, spec: ToolSpec, credentials: dict) -> bool:
        """
        Pre-flight auth validation.

        For tools with auth_required=True, checks that credentials
        contains a key matching the service name.

        Args:
            spec:        Tool to validate access for.
            credentials: Dict of available credentials/API keys.

        Returns:
            True if access is allowed.
        """
        if not spec.auth_required:
            return True

        # Check if there's a credential key for this service
        service_key = f"{spec.service}_api_key"
        has_creds = service_key in credentials or spec.service in credentials

        if not has_creds:
            logger.warning(
                f"ToolRegistry: auth required for {spec.tool_id!r} "
                f"but no credential found for service={spec.service!r}"
            )
        return has_creds

    # ── Private ───────────────────────────────────────────────────────────

    def _load_manifest(self, path: Path) -> list[ToolSpec]:
        """Load and parse tool_manifest.json into ToolSpec objects."""
        if not path.exists():
            logger.error(f"ToolRegistry: manifest not found at {path}")
            return []

        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            specs = []
            for entry in data.get("tools", []):
                specs.append(ToolSpec(
                    tool_id=entry["tool_id"],
                    action=entry["action"],
                    service=entry["service"],
                    description=entry.get("description", ""),
                    module=entry["module"],
                    class_name=entry["class"],
                    entry_method=entry.get("entry_method", "run"),
                    tags=entry.get("tags", []),
                    auth_required=entry.get("auth_required", False),
                    timeout_ms=entry.get("timeout_ms", 10000),
                ))
            return specs
        except (json.JSONDecodeError, KeyError) as e:
            logger.error(f"ToolRegistry: failed to parse manifest: {e}")
            return []

    def _instantiate(self, spec: ToolSpec) -> Any:
        """Dynamically import the module and instantiate the tool class."""
        try:
            module = importlib.import_module(spec.module)
            cls = getattr(module, spec.class_name)
            instance = cls()
            logger.debug(f"ToolRegistry: instantiated {spec.class_name} for {spec.tool_id!r}")
            return instance
        except ImportError as e:
            logger.error(f"ToolRegistry: cannot import {spec.module}: {e}")
            raise
        except AttributeError as e:
            logger.error(f"ToolRegistry: {spec.class_name} not found in {spec.module}: {e}")
            raise
