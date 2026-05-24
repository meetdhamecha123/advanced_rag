"""
LLM Client — backward-compatible facade over the LLM Gateway.

Previously, this was the only LLM client using OpenAI SDK with Gemini.
Now it delegates to the LLMGateway, which handles multi-provider key
rotation automatically. All existing code that uses GeminiClient()
continues to work without changes.

Migration path:
  - Old: GeminiClient().generate(prompt)  → uses 1 Gemini key
  - New: GeminiClient().generate(prompt)  → routes through Gateway
         (21 keys, 3 providers, automatic failover)
"""

from typing import Optional, AsyncIterator

from loguru import logger

from app.llm.gateway import LLMGateway
from app.llm.task_router import TaskType


class GeminiClient:
    """
    Backward-compatible LLM client.

    Singleton facade that delegates all calls to the LLMGateway.
    All existing consumers (AnswerSynthesizer, ChainOfThought,
    QueryDecomposer, etc.) continue working without changes.
    """

    _instance: Optional["GeminiClient"] = None

    def __new__(cls) -> "GeminiClient":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if hasattr(self, "_gateway"):
            return
        self._gateway = LLMGateway.get_instance()
        logger.info(
            f"GeminiClient initialized → delegating to LLMGateway "
            f"({self._gateway.total_keys} keys)"
        )

    async def generate(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        task_type: Optional[TaskType] = None,
    ) -> str:
        """
        Generate a response from the LLM.

        Args:
            prompt: User prompt / full prompt with context.
            system_instruction: Optional system message.
            task_type: Optional task category for smart model routing.

        Returns:
            Generated text response.
        """
        return await self._gateway.generate(
            prompt=prompt,
            system_instruction=system_instruction,
            task_type=task_type,
        )

    async def generate_stream(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        task_type: Optional[TaskType] = None,
    ) -> AsyncIterator[str]:
        """
        Stream a response from the LLM chunk by chunk.

        Args:
            prompt: User prompt / full prompt with context.
            system_instruction: Optional system message.
            task_type: Optional task category for smart model routing.

        Yields:
            Text chunks as they arrive from the API.
        """
        async for chunk in self._gateway.generate_stream(
            prompt=prompt,
            system_instruction=system_instruction,
            task_type=task_type,
        ):
            yield chunk

    @property
    def is_available(self) -> bool:
        """Check if the LLM client is properly configured."""
        return self._gateway.is_available
