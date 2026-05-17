"""
OpenCode Zen Provider — uses OpenAI SDK with OpenCode Zen's base URL.
OpenCode Zen provides free LLM models (MiniMax, DeepSeek, Nemotron)
via an OpenAI-compatible API endpoint.
"""

from typing import Optional, AsyncIterator, AsyncGenerator

from loguru import logger

from app.llm.providers.base import LLMProvider, LLMResponse, ProviderType
from app.core.exceptions import LLMError, LLMRateLimitError, LLMTimeoutError

class OpenCodeProvider(LLMProvider):
    """
    OpenCode Zen LLM provider using OpenAI SDK with custom base_url.
    Free models available:
      - minimax-m2-5-free     (summarization, general)
      - deepseek-v4-flash-free (code, SQL generation)
      - nemotron-3-super-free  (deep reasoning, validation)
    """

    provider_type = ProviderType.OPENCODE

    def __init__(self):
        from app.config.settings import get_settings
        self._base_url = get_settings().opencode_base_url

    def _get_client(self, api_key: str):
        """Create an AsyncOpenAI client pointed at OpenCode Zen."""
        from openai import AsyncOpenAI
        return AsyncOpenAI(
            api_key=api_key,
            base_url=self._base_url,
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
        """Generate a response via OpenCode Zen API."""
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
                raise LLMError(message="OpenCode Zen returned empty response")
            usage = None
            if response.usage:
                usage = {
                    "prompt_tokens": response.usage.prompt_tokens,
                    "completion_tokens": response.usage.completion_tokens,
                    "total_tokens": response.usage.total_tokens,
                }
            return LLMResponse(
                content=content,
                provider=ProviderType.OPENCODE,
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
    ) -> AsyncGenerator[str, None]:
        """Stream a response via OpenCode Zen API."""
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
            logger.error(f"OpenCode Zen streaming failed: {e}")
            self._handle_error(e)

    def validate_key(self, api_key: str) -> bool:
        """Check if key looks like a valid OpenCode Zen API key."""
        return bool(api_key and api_key.startswith("sk-") and len(api_key) > 20)

    @staticmethod
    def _handle_error(e: Exception) -> None:
        """Convert provider-specific exceptions to our exception hierarchy."""
        error_str = str(e).lower()
        if "429" in error_str or "rate" in error_str or "quota" in error_str:
            raise LLMRateLimitError()
        if "timeout" in error_str or "deadline" in error_str:
            raise LLMTimeoutError(timeout=60)
        raise LLMError(
            message=f"OpenCode Zen generation failed: {str(e)}", detail=str(e)
        )