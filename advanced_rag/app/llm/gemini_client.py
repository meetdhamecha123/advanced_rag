"""
LLM Client — uses OpenAI SDK with Gemini-compatible base URL.
This approach works with any OpenAI-compatible API (Gemini, OpenAI, Azure, etc.)
Just change base_url + api_key to swap LLM providers.
"""

from typing import Optional, AsyncIterator

from loguru import logger
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)

from app.config.settings import get_settings
from app.core.exceptions import LLMError, LLMRateLimitError, LLMTimeoutError


class GeminiClient:
    """
    LLM client using OpenAI SDK pointed at Gemini's OpenAI-compatible endpoint.
    Singleton — client initialized once, reused across requests.
    
    Why OpenAI SDK instead of google-generativeai?
    - More stable, battle-tested SDK
    - Same code works with OpenAI, Gemini, Azure, any compatible API
    - Better streaming support
    - Swap providers by changing base_url + api_key
    """

    _instance: Optional["GeminiClient"] = None
    _client = None
    _async_client = None

    def __new__(cls) -> "GeminiClient":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if self._client is not None:
            return
        self.settings = get_settings()
        self._init_client()

    def _init_client(self) -> None:
        """Initialize OpenAI client with Gemini base URL."""
        if not self.settings.gemini_api_key:
            logger.warning("GEMINI_API_KEY not configured — LLM calls will fail")
            return

        try:
            from openai import OpenAI, AsyncOpenAI

            GeminiClient._client = OpenAI(
                api_key=self.settings.gemini_api_key,
                base_url=self.settings.gemini_base_url,
            )

            GeminiClient._async_client = AsyncOpenAI(
                api_key=self.settings.gemini_api_key,
                base_url=self.settings.gemini_base_url,
            )

            logger.info(f"LLM client initialized (model: {self.settings.gemini_model})")

        except ImportError:
            raise LLMError(
                message="openai package not installed. Run: pip install openai"
            )
        except Exception as e:
            logger.error(f"Failed to initialize LLM client: {e}")
            raise LLMError(message="Failed to initialize LLM client", detail=str(e))

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        retry=retry_if_exception_type((ConnectionError, TimeoutError)),
        reraise=True,
    )
    async def generate(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
    ) -> str:
        """
        Generate a response from the LLM.

        Args:
            prompt: User prompt / full prompt with context.
            system_instruction: Optional system message.

        Returns:
            Generated text response.
        """
        if self._async_client is None:
            raise LLMError(message="LLM client not initialized. Set GEMINI_API_KEY.")

        messages = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        try:
            response = await self._async_client.chat.completions.create(
                model=self.settings.gemini_model,
                messages=messages,
                temperature=self.settings.gemini_temperature,
                max_tokens=self.settings.gemini_max_tokens,
            )

            content = response.choices[0].message.content
            if not content:
                raise LLMError(message="LLM returned empty response")

            return content

        except LLMError:
            raise
        except Exception as e:
            error_str = str(e).lower()
            if "429" in error_str or "rate" in error_str or "quota" in error_str:
                raise LLMRateLimitError()
            if "timeout" in error_str or "deadline" in error_str:
                raise LLMTimeoutError(timeout=self.settings.gemini_timeout)
            raise LLMError(
                message=f"LLM generation failed: {str(e)}", detail=str(e)
            )

    async def generate_stream(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
    ) -> AsyncIterator[str]:
        """
        Stream a response from the LLM chunk by chunk.

        Yields:
            Text chunks as they arrive from the API.
        """
        if self._async_client is None:
            raise LLMError(message="LLM client not initialized. Set GEMINI_API_KEY.")

        messages = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        try:
            stream = await self._async_client.chat.completions.create(
                model=self.settings.gemini_model,
                messages=messages,
                temperature=self.settings.gemini_temperature,
                max_tokens=self.settings.gemini_max_tokens,
                stream=True,
            )

            async for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content

        except Exception as e:
            logger.error(f"LLM streaming failed: {e}")
            raise LLMError(message=f"Streaming failed: {str(e)}")

    @property
    def is_available(self) -> bool:
        """Check if the LLM client is properly configured."""
        return self._async_client is not None
