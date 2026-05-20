"""
Agent Spawner — creates task-scoped agent instances (not singletons).

Phase 3 (Step 6).

The existing AgentRegistry is a singleton — one agent instance per role,
reused across all queries. This is fine for the sequential linear pipeline
but unsafe for parallel DAG execution where two tasks of the same type
could run concurrently (e.g. two RETRIEVE_DOCUMENTS tasks).

AgentSpawner creates a FRESH, isolated agent instance per task:
  - No state leakage between tasks
  - Each agent starts clean (empty _last_provider, _last_model)
  - Agents are garbage collected when their task completes

Used by WaveExecutor._execute_task() for DAG execution.
The singleton AgentRegistry continues to be used by the linear pipeline.

Usage:
    spawner = AgentSpawner()
    agent = spawner.spawn("RETRIEVE_DOCUMENTS", {"query": "..."})
    await agent.execute(task_scoped_context)
"""

import importlib
from typing import Optional

from loguru import logger

from app.tools.tool_registry import ToolRegistry
from app.agents.base_agent import BaseAgent


class AgentSpawner:
    """
    Factory that creates task-scoped, non-singleton agent instances.

    Each spawn() call returns a NEW agent object — not cached, not shared.
    The agent is scoped to a single task and garbage collected after use.

    Credential isolation:
        assign_credentials() injects only the API keys relevant to the
        agent's service (e.g. a Qdrant agent won't get a Slack token).
    """

    def __init__(self):
        self._registry = ToolRegistry()

    # ── Public API ────────────────────────────────────────────────────────

    def spawn(self, action: str, task_params: dict) -> Optional[BaseAgent]:
        """
        Create a fresh agent instance scoped to a single task.

        Resolves the tool spec from the ToolRegistry to find the module
        and class, then dynamically imports and instantiates a NEW instance.

        Args:
            action:      The task action (e.g. "RETRIEVE_DOCUMENTS").
            task_params: Task parameters — used to extract 'service' if needed.

        Returns:
            A fresh BaseAgent instance, or None if resolution fails.
        """
        service = task_params.get("service", "")

        try:
            spec = self._registry.lookup(action, service)
        except KeyError:
            # Try to find by action alone — iterate specs
            all_specs = self._registry.list_tools()
            matching = [s for s in all_specs if s.action.upper() == action.upper()]
            if not matching:
                logger.warning(f"AgentSpawner: no tool found for action={action!r}")
                return None
            spec = matching[0]

        try:
            module = importlib.import_module(spec.module)
            cls = getattr(module, spec.class_name)

            # Instantiate fresh — NOT from singleton registry
            agent = cls()

            logger.debug(
                f"AgentSpawner: spawned {spec.class_name} "
                f"(id={id(agent):#x}) for action={action!r}"
            )
            return agent

        except (ImportError, AttributeError) as e:
            logger.error(
                f"AgentSpawner: failed to spawn {spec.class_name} "
                f"from {spec.module}: {e}"
            )
            return None

    def assign_credentials(
        self,
        agent: BaseAgent,
        credentials: dict,
        service: str,
    ) -> None:
        """
        Inject only the credentials this agent's service needs.

        Security: a Gmail agent should not receive a Qdrant API key.
        This scopes credentials by service name prefix matching.

        Args:
            agent:       The spawned agent instance.
            credentials: Full credentials dict (all services).
            service:     The service this agent operates on.
        """
        # Keep only keys that contain the service name
        scoped = {
            k: v
            for k, v in credentials.items()
            if service.lower() in k.lower()
        }

        agent._credentials = scoped  # type: ignore[attr-defined]

        if scoped:
            logger.debug(
                f"AgentSpawner: assigned {len(scoped)} credential(s) "
                f"to {type(agent).__name__} for service={service!r}"
            )

    def spawn_with_credentials(
        self,
        action: str,
        task_params: dict,
        credentials: Optional[dict] = None,
    ) -> Optional[BaseAgent]:
        """
        Convenience: spawn + assign credentials in one call.

        Args:
            action:      Task action string.
            task_params: Task params (must include 'service' for credential scoping).
            credentials: Optional credentials dict.

        Returns:
            Fresh agent instance with credentials injected, or None.
        """
        agent = self.spawn(action, task_params)
        if agent is None:
            return None

        if credentials:
            service = task_params.get("service", "")
            self.assign_credentials(agent, credentials, service)

        return agent
