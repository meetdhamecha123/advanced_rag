"""
Agent Registry — discovers, registers, and instantiates agents by role.

The orchestrator uses the registry to get agents without hardcoding
specific agent classes. This enables easy addition of new agents.

Usage:
    registry = AgentRegistry()
    router = registry.get(AgentRole.ROUTER)
    result = await router.run(context)
"""

from typing import Optional

from loguru import logger

from app.agents.base_agent import BaseAgent, AgentRole


class AgentRegistry:
    """
    Singleton registry for all available agents.

    Agents are lazily instantiated on first request and cached.
    """

    _instance: Optional["AgentRegistry"] = None
    _agents: dict[AgentRole, BaseAgent] = {}

    def __new__(cls) -> "AgentRegistry":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def register(self, agent: BaseAgent) -> None:
        """Register an agent instance by its role."""
        self._agents[agent.role] = agent
        logger.debug(f"Registered agent: {agent.name} ({agent.role.value})")

    def get(self, role: AgentRole) -> BaseAgent:
        """
        Get an agent by role. Lazy-loads if not yet registered.

        Args:
            role: The agent role to retrieve.

        Returns:
            The agent instance.

        Raises:
            KeyError: If no agent is registered for the role.
        """
        if role not in self._agents:
            # Lazy-load the agent
            self._lazy_load(role)

        if role not in self._agents:
            raise KeyError(f"No agent registered for role: {role.value}")

        return self._agents[role]

    def _lazy_load(self, role: AgentRole) -> None:
        """Lazy-load an agent class by role."""
        try:
            if role == AgentRole.INTENT_PARSER:
                from app.agents.intent_parser import IntentParserAgent
                self.register(IntentParserAgent())

            elif role == AgentRole.ROUTER:
                from app.agents.router_agent import RouterAgent
                self.register(RouterAgent())

            elif role == AgentRole.REASONING:
                from app.agents.reasoning_agent import ReasoningAgent
                self.register(ReasoningAgent())

            elif role == AgentRole.DECOMPOSITION:
                from app.agents.decomposition_agent import DecompositionAgent
                self.register(DecompositionAgent())

            elif role == AgentRole.RETRIEVAL:
                from app.agents.retrieval_agent import RetrievalAgent
                self.register(RetrievalAgent())

            elif role == AgentRole.SYNTHESIS:
                from app.agents.synthesis_agent import SynthesisAgent
                self.register(SynthesisAgent())

            elif role == AgentRole.VALIDATOR:
                from app.agents.validator_agent import ValidatorAgent
                self.register(ValidatorAgent())

        except ImportError as e:
            logger.warning(f"Could not load agent for role {role.value}: {e}")

    def list_agents(self) -> list[dict]:
        """List all registered agents (for monitoring)."""
        return [
            {
                "role": agent.role.value,
                "name": agent.name,
                "icon": agent.icon,
            }
            for agent in self._agents.values()
        ]

    @classmethod
    def reset(cls) -> None:
        """Reset the registry (for testing)."""
        cls._instance = None
        cls._agents = {}
