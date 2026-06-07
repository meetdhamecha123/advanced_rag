"""
Groq Provider — uses the native Groq Python SDK.

Groq provides extremely fast inference for open-source models
like Llama 3.3 70B. The native SDK has better streaming support
than using OpenAI compatibility mode.
"""

from typing import Optional, AsyncIterator, NoReturn

from loguru import logger

from app.llm.providers.base import LLMProvider, LLMResponse, ProviderType
from app.core.exceptions import LLMError, LLMRateLimitError, LLMTimeoutError


class GroqProvider(LLMProvider):
    """
    Groq LLM provider using the native Groq SDK.

    Groq specializes in fast inference for open-source models.
    Supported models: llama-3.3-70b-versatile, mixtral-8x7b, etc.
    """

    provider_type = ProviderType.GROQ

    def _get_client(self, api_key: str):
        """Create an async Groq client for the given API key."""
        try:
            from groq import AsyncGroq
            return AsyncGroq(api_key=api_key, timeout=30.0)
        except ImportError:
            raise LLMError(
                message="groq package not installed. Run: pip install groq"
            )

    async def generate(
        self,
        api_key: str,
        prompt: str,
        model: str,
        system_instruction: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> LLMResponse:
        """Generate a response via Groq API."""
        client = self._get_client(api_key)

        messages = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        try:
            response = await client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )

            content = response.choices[0].message.content
            if not content:
                raise LLMError(message="Groq returned empty response")

            usage = None
            if response.usage:
                usage = {
                    "prompt_tokens": response.usage.prompt_tokens,
                    "completion_tokens": response.usage.completion_tokens,
                    "total_tokens": response.usage.total_tokens,
                }

            return LLMResponse(
                content=content,
                provider=ProviderType.GROQ,
                model=model,
                usage=usage,
            )

        except LLMError:
            raise
        except Exception as e:
            self._handle_error(e)

    async def generate_stream(
        self,
        api_key: str,
        prompt: str,
        model: str,
        system_instruction: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> AsyncIterator[str]:
        """Stream a response via Groq API."""
        client = self._get_client(api_key)

        messages = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        try:
            stream = await client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                stream=True,
            )

            async for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content

        except Exception as e:
            logger.error(f"Groq streaming failed: {e}")
            self._handle_error(e)

    def validate_key(self, api_key: str) -> bool:
        """Check if key looks like a valid Groq API key."""
        return bool(api_key and api_key.startswith("gsk_") and len(api_key) > 20)

    @staticmethod
    def _handle_error(e: Exception) -> NoReturn:
        """Convert provider-specific exceptions to our exception hierarchy."""
        error_str = str(e).lower()
        if "429" in error_str or "rate" in error_str or "quota" in error_str:
            raise LLMRateLimitError()
        if "timeout" in error_str or "deadline" in error_str:
            raise LLMTimeoutError(timeout=60)
        raise LLMError(message=f"Groq generation failed: {str(e)}", detail=str(e))
