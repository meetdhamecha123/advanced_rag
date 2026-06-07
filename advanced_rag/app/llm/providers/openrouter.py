"""
OpenRouter Provider — uses OpenAI SDK with OpenRouter's base URL.

OpenRouter aggregates hundreds of models (free and paid) behind a
single API. We use it as the third fallback provider, primarily
targeting free models like Gemma 4 31B.
"""

from typing import Optional, AsyncIterator, NoReturn

from loguru import logger

from app.llm.providers.base import LLMProvider, LLMResponse, ProviderType
from app.core.exceptions import LLMError, LLMRateLimitError, LLMTimeoutError


# OpenRouter's OpenAI-compatible endpoint
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class OpenRouterProvider(LLMProvider):
    """
    OpenRouter LLM provider using OpenAI SDK with custom base_url.

    OpenRouter provides access to many models (free and paid).
    Free models: google/gemma-4-31b-it:free, etc.
    """

    provider_type = ProviderType.OPENROUTER

    def _get_client(self, api_key: str):
        """Create an AsyncOpenAI client pointed at OpenRouter."""
        from openai import AsyncOpenAI
        return AsyncOpenAI(
            api_key=api_key,
            base_url=OPENROUTER_BASE_URL,
            timeout=30.0,
            default_headers={
                "HTTP-Referer": "https://advanced-rag.local",
                "X-OpenRouter-Title": "Advanced RAG System",
            },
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
        """Generate a response via OpenRouter API."""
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
                raise LLMError(message="OpenRouter returned empty response")

            usage = None
            if response.usage:
                usage = {
                    "prompt_tokens": response.usage.prompt_tokens,
                    "completion_tokens": response.usage.completion_tokens,
                    "total_tokens": response.usage.total_tokens,
                }

            return LLMResponse(
                content=content,
                provider=ProviderType.OPENROUTER,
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
        """Stream a response via OpenRouter API."""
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
            logger.error(f"OpenRouter streaming failed: {e}")
            self._handle_error(e)

    def validate_key(self, api_key: str) -> bool:
        """Check if key looks like a valid OpenRouter API key."""
        # OpenRouter keys typically start with "sk-or-"
        return bool(api_key and len(api_key) > 10)

    @staticmethod
    def _handle_error(e: Exception) -> NoReturn:
        """Convert provider-specific exceptions to our exception hierarchy."""
        error_str = str(e).lower()
        if "429" in error_str or "rate" in error_str or "quota" in error_str:
            raise LLMRateLimitError()
        if "timeout" in error_str or "deadline" in error_str:
            raise LLMTimeoutError(timeout=60)
        raise LLMError(
            message=f"OpenRouter generation failed: {str(e)}", detail=str(e)
        )
