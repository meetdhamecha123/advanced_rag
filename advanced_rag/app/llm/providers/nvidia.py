"""
NVIDIA NIM Provider — OpenAI-compatible API via integrate.api.nvidia.com

Supports any NVIDIA NIM model (e.g. moonshotai/kimi-k2, meta/llama-3.1-70b-instruct)
using the standard OpenAI Python SDK against the NVIDIA base URL.
"""

from typing import Optional, AsyncIterator, NoReturn

from loguru import logger

from app.llm.providers.base import LLMProvider, LLMResponse, ProviderType
from app.core.exceptions import LLMError, LLMRateLimitError, LLMTimeoutError
from app.config.settings import get_settings


class NvidiaProvider(LLMProvider):
    """
    NVIDIA NIM LLM provider via OpenAI-compatible API.

    Uses the openai SDK pointed at NVIDIA's inference endpoint:
        https://integrate.api.nvidia.com/v1
    """

    provider_type = ProviderType.NVIDIA

    def _get_client(self, api_key: str):
        """Create an async OpenAI client aimed at the NVIDIA endpoint."""
        try:
            from openai import AsyncOpenAI
            settings = get_settings()
            return AsyncOpenAI(
                api_key=api_key,
                base_url=settings.nvidia_base_url,
                timeout=15.0,  # Short timeout — only 1 key, fail fast to Gemini/Groq
            )
        except ImportError:
            raise LLMError(
                message="openai package not installed. Run: pip install openai"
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
        """Generate a response via NVIDIA NIM API."""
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
                raise LLMError(message="NVIDIA returned empty response")

            usage = None
            if response.usage:
                usage = {
                    "prompt_tokens": response.usage.prompt_tokens,
                    "completion_tokens": response.usage.completion_tokens,
                    "total_tokens": response.usage.total_tokens,
                }

            return LLMResponse(
                content=content,
                provider=ProviderType.NVIDIA,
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
        """Stream a response via NVIDIA NIM API."""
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
            logger.error(f"NVIDIA streaming failed: {e}")
            self._handle_error(e)

    def validate_key(self, api_key: str) -> bool:
        """Check if key looks like a valid NVIDIA API key."""
        return bool(api_key and api_key.startswith("nvapi-") and len(api_key) > 20)

    @staticmethod
    def _handle_error(e: Exception) -> NoReturn:
        """Convert provider-specific exceptions to our exception hierarchy."""
        error_str = str(e).lower()
        if "429" in error_str or "rate" in error_str or "quota" in error_str:
            raise LLMRateLimitError()
        if "timeout" in error_str or "deadline" in error_str:
            raise LLMTimeoutError(timeout=60)
        raise LLMError(message=f"NVIDIA generation failed: {str(e)}", detail=str(e))
