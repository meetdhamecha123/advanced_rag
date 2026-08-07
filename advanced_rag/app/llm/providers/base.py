"""
Abstract LLM Provider — defines the contract all providers must implement.

Every provider (Gemini, Groq, OpenRouter) implements this interface.
The Gateway calls providers through this abstraction, enabling seamless
failover across different LLM backends.
"""

from abc import ABC, abstractmethod
from enum import Enum
from typing import Optional, AsyncIterator, AsyncGenerator
from dataclasses import dataclass


class ProviderType(str, Enum):
    """Supported LLM provider types."""
    GEMINI = "gemini"
    GROQ = "groq"
    OPENROUTER = "openrouter"
    NVIDIA = "nvidia"
    BEDROCK = "bedrock"
    ANTHROPIC = "anthropic"   # Claude via Anthropic's OpenAI-compatible endpoint
    OPENAI = "openai"         # GPT reasoning models (gpt-5.6-sol) via the official SDK


@dataclass
class LLMResponse:
    """Standardized response from any LLM provider."""
    content: str
    provider: ProviderType
    model: str
    usage: Optional[dict] = None  # token counts if available


class LLMProvider(ABC):
    """
    Abstract base class for LLM providers.

    Each provider manages its own client SDK and exposes a unified
    generate/stream interface. The Gateway rotates API keys and
    delegates to the appropriate provider.
    """

    provider_type: ProviderType

    @abstractmethod
    async def generate(
        self,
        api_key: str,
        prompt: str,
        model: str,
        system_instruction: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> LLMResponse:
        """
        Generate a complete response from the LLM.

        Args:
            api_key: API key to use for this request.
            prompt: User prompt / full prompt with context.
            model: Model identifier (e.g. 'gemini-2.5-flash').
            system_instruction: Optional system message.
            temperature: Sampling temperature.
            max_tokens: Maximum output tokens.

        Returns:
            LLMResponse with generated text and metadata.

        Raises:
            LLMRateLimitError: If the API returns 429.
            LLMTimeoutError: If the request times out.
            LLMError: For other failures.
        """
        ...

    @abstractmethod
    def generate_stream(
        self,
        api_key: str,
        prompt: str,
        model: str,
        system_instruction: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> AsyncIterator[str]:
        """
        Stream a response from the LLM chunk by chunk.

        Note: Implementations MUST be async generator functions (async def + yield).
        This abstract stub is intentionally non-async so Pyright correctly matches
        the AsyncIterator[str] return type of async generator overrides.

        Yields:
            Text chunks as they arrive from the API.
        """
        ...

    @abstractmethod
    def validate_key(self, api_key: str) -> bool:
        """Quick check if an API key looks valid (format check, not API call)."""
        ...
