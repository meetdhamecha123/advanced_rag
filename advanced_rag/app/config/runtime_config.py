"""Runtime-editable config overrides (backing the Settings UI).

Pydantic `Settings` are env-driven and effectively immutable at runtime. This tiny layer
persists a small whitelist of user-tunable knobs (LLM reasoning effort + the deep-research
budget) to a JSON file so the Settings page can change them and have them take effect
immediately — no `.env` edit + restart. Anything NOT overridden falls back to the
env-driven `Settings` default via `effective()`.

Reads are cached against the file's mtime because `effective()`/`get_runtime_config()` sit
on the LLM hot path (`gateway._reasoning_kwargs`) — we must not stat+parse JSON per call
churn, but we still pick up an edit the instant the file changes.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from loguru import logger

# Overridable keys → (kind, min, max). Anything not here is ignored on write.
_ALLOWED: dict[str, tuple] = {
    "bedrock_reasoning_effort": ("effort", None, None),
    "agent_max_iterations": ("int", 3, 30),
    "agent_adaptive_iterations": ("bool", None, None),
    "agent_adaptive_llm": ("bool", None, None),
    "agent_verify_completion": ("bool", None, None),
    "db_schema_sample_values": ("bool", None, None),
    "db_schema_sample_values_count": ("int", 1, 10),
    "mcp_auto_confirm": ("bool", None, None),
    "deep_research_max_subquestions": ("int", 1, 12),
    "deep_research_max_rounds": ("int", 1, 5),
    "deep_research_fetch_top": ("int", 0, 20),
    "deep_research_max_cited": ("int", 1, 30),
}
_EFFORT_VALUES = {"low", "medium", "high"}
_TRUE = {"true", "1", "yes", "on"}
_FALSE = {"false", "0", "no", "off"}

# mtime-keyed cache so hot-path reads don't re-parse the file every call.
_cache: dict[str, Any] = {}
_cache_mtime: Optional[float] = None


def _path() -> Path:
    """storage/runtime_config.json, resolved from the package (cwd-independent)."""
    base = Path(__file__).resolve().parents[2] / "storage"
    base.mkdir(parents=True, exist_ok=True)
    return base / "runtime_config.json"


def get_runtime_config() -> dict[str, Any]:
    """Current persisted overrides (only the keys the user actually changed). Never raises."""
    global _cache, _cache_mtime
    try:
        p = _path()
        if not p.exists():
            _cache, _cache_mtime = {}, None
            return {}
        mtime = p.stat().st_mtime
        if mtime != _cache_mtime:
            raw = json.loads(p.read_text("utf-8"))
            _cache = {k: v for k, v in raw.items() if k in _ALLOWED}
            _cache_mtime = mtime
        return dict(_cache)
    except Exception as e:  # a corrupt/locked file must never break a request
        logger.warning(f"runtime_config read failed ({e}); using defaults")
        return {}


def _coerce(key: str, value: Any) -> Any:
    """Validate + clamp a single value to its whitelist envelope. Raises ValueError."""
    kind, lo, hi = _ALLOWED[key]
    if kind == "effort":
        v = str(value).strip().lower()
        if v not in _EFFORT_VALUES:
            raise ValueError(f"{key} must be one of {sorted(_EFFORT_VALUES)}")
        return v
    if kind == "bool":
        if isinstance(value, bool):
            return value
        v = str(value).strip().lower()
        if v in _TRUE:
            return True
        if v in _FALSE:
            return False
        raise ValueError(f"{key} must be a boolean")
    if kind == "int":
        try:
            v = int(value)
        except (TypeError, ValueError):
            raise ValueError(f"{key} must be an integer")
        if lo is not None:
            v = max(lo, v)
        if hi is not None:
            v = min(hi, v)
        return v
    return value


def set_runtime_config(patch: dict[str, Any]) -> dict[str, Any]:
    """Validate + clamp + persist a partial override patch; returns the full override set.

    Unknown keys are ignored. Raises ValueError on an invalid value (endpoint → HTTP 400).
    """
    global _cache_mtime
    current = get_runtime_config()
    for k, v in (patch or {}).items():
        if k not in _ALLOWED:
            continue
        current[k] = _coerce(k, v)
    _path().write_text(json.dumps(current, indent=2), encoding="utf-8")
    _cache_mtime = None  # force a re-read on the next get
    logger.info(f"runtime_config updated: {sorted(k for k in (patch or {}) if k in _ALLOWED)}")
    return current


def effective(settings) -> dict[str, Any]:
    """Env-driven `Settings` defaults merged with persisted overrides → what services use."""
    o = get_runtime_config()
    return {
        "bedrock_reasoning_effort": o.get(
            "bedrock_reasoning_effort", settings.bedrock_reasoning_effort),
        "agent_max_iterations": o.get(
            "agent_max_iterations", settings.agent_max_iterations),
        "agent_adaptive_iterations": o.get(
            "agent_adaptive_iterations", settings.agent_adaptive_iterations),
        "agent_adaptive_llm": o.get(
            "agent_adaptive_llm", settings.agent_adaptive_llm),
        "agent_verify_completion": o.get(
            "agent_verify_completion", settings.agent_verify_completion),
        "db_schema_sample_values": o.get(
            "db_schema_sample_values", settings.db_schema_sample_values),
        "db_schema_sample_values_count": o.get(
            "db_schema_sample_values_count", settings.db_schema_sample_values_count),
        "mcp_auto_confirm": o.get(
            "mcp_auto_confirm", settings.mcp_auto_confirm),
        "deep_research_max_subquestions": o.get(
            "deep_research_max_subquestions", settings.deep_research_max_subquestions),
        "deep_research_max_rounds": o.get(
            "deep_research_max_rounds", settings.deep_research_max_rounds),
        "deep_research_fetch_top": o.get(
            "deep_research_fetch_top", settings.deep_research_fetch_top),
        "deep_research_max_cited": o.get(
            "deep_research_max_cited", settings.deep_research_max_cited),
    }
