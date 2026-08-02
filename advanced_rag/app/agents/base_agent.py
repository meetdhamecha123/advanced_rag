"""
Base Agent — abstract class that all specialized agents inherit from.

Every agent follows the same lifecycle:
  1. plan()    — Decide what to do (optional, some agents skip this)
  2. execute() — Do the work (required, main logic)
  3. reflect() — Check the result quality (optional, validators use this)

Agents communicate through the shared AgentContext object.
Each agent reads its inputs from the context and writes its outputs back.
"""

import time
from abc import ABC, abstractmethod
from enum import Enum
from typing import Any, Optional

from loguru import logger

from app.agents.agent_context import AgentContext
from app.llm.gateway import LLMGateway


class AgentRole(str, Enum):
    """Defines the roles available in the multi-agent system."""
    INTENT_PARSER = "intent_parser"   # Phase 1 — extracts structured actions from prompts
    ROUTER = "router"
    REASONING = "reasoning"
    DECOMPOSITION = "decomposition"
    RETRIEVAL = "retrieval"
    SYNTHESIS = "synthesis"
    VALIDATOR = "validator"


class BaseAgent(ABC):
    """
    Abstract base class for all agents.

    Subclasses MUST implement:
      - role: AgentRole class attribute
      - name: Human-readable name
      - icon: Emoji for the thinking UI
      - execute(context): Main agent logic

    Subclasses MAY override:
      - plan(context): Pre-execution planning
      - reflect(context): Post-execution quality check
    """

    role: AgentRole
    name: str = "Agent"
    icon: str = "🤖"

    def __init__(self):
        self._gateway = LLMGateway.get_instance()
        self._last_provider: str = ""   # Set by _llm_call after each LLM call
        self._last_model: str = ""      # Set by _llm_call after each LLM call

    async def run(self, context: AgentContext) -> AgentContext:
        """
        Full agent lifecycle: plan → execute → reflect.

        This is called by the orchestrator. Agents should NOT override
        this method — override plan/execute/reflect instead.

        Args:
            context: Shared agent context.

        Returns:
            The same context with this agent's outputs added.
        """
        start = time.perf_counter()

        try:
            # Step 1: Plan (optional)
            await self.plan(context)

            # Step 2: Execute (required)
            await self.execute(context)

            # Step 3: Reflect (optional)
            await self.reflect(context)

            elapsed_ms = (time.perf_counter() - start) * 1000

            # Record thinking step for the UI (with provider/model if an LLM call was made)
            context.add_thinking_step(
                agent=self.role.value,
                step=self._get_summary(context),
                icon=self.icon,
                elapsed_ms=round(elapsed_ms, 1),
                provider=self._last_provider,
                model=self._last_model,
            )

            logger.info(
                f"{self.icon} {self.name} completed in {elapsed_ms:.0f}ms"
            )

        except Exception as e:
            elapsed_ms = (time.perf_counter() - start) * 1000
            logger.error(f"❌ {self.name} failed after {elapsed_ms:.0f}ms: {e}")

            context.add_thinking_step(
                agent=self.role.value,
                step=f"Failed: {str(e)[:100]}",
                icon="❌",
                elapsed_ms=round(elapsed_ms, 1),
            )
            raise

        return context

    async def plan(self, context: AgentContext) -> None:
        """
        Pre-execution planning step (optional).

        Override this to add planning logic before execution.
        Default: no-op.
        """
        pass

    @abstractmethod
    async def execute(self, context: AgentContext) -> None:
        """
        Main agent logic (required).

        Read inputs from context, do work, write outputs to context.
        This is where the core intelligence of the agent lives.
        """
        ...

    async def reflect(self, context: AgentContext) -> None:
        """
        Post-execution quality check (optional).

        Override this to validate the agent's output.
        Default: no-op.
        """
        pass

    def _get_summary(self, context: AgentContext) -> str:
        """
        Generate a human-readable summary of what this agent did.

        Override in subclasses for specific summaries.
        Default: generic completion message.
        """
        return f"{self.name} completed"

    async def _llm_call(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        task_type: Optional[str] = None,
        context: Optional[Any] = None,
    ) -> str:
        """
        Convenience method for making LLM calls through the gateway.

        All agents should use this instead of creating their own clients.
        The gateway handles key rotation, provider failover, and
        task-based model routing automatically.

        After the call, self._last_provider and self._last_model are set
        so the thinking step can include which provider/model was used.

        Args:
            prompt: The prompt to send.
            system_instruction: Optional system message.
            task_type: Optional task category for model routing.
                       One of: "classify", "synthesize", "code", "reason", "general".
            context: Optional AgentContext. When it carries a `model_override`, that
                     model is forced for this call — this is how the per-question tier
                     chosen by the ModelRouter reaches the individual agents. Passing
                     no context preserves the previous task-based routing exactly.
        """
        from app.llm.task_router import TaskType
        tt = TaskType(task_type) if task_type else None

        override = getattr(context, "model_override", None) if context else None
        kwargs = {"model_override": override} if override else {}

        response = await self._gateway.generate_full(
            prompt=prompt,
            system_instruction=system_instruction,
            task_type=tt,
            **kwargs,
        )

        # Store metadata for thinking trace
        self._last_provider = response.provider.value if hasattr(response.provider, 'value') else str(response.provider)
        self._last_model = response.model

        return response.content
