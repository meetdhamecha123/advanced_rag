"""
OpenAI Provider — GPT reasoning models (gpt-5.6-sol) via the official OpenAI SDK.

Mirrors the Claude provider's shape so the whole app can be pointed here by config
alone (LLM_PROVIDER_PRIORITY=openai). Auth: GPT_SOL_API_KEY. Model: settings.openai_model.

Three API constraints were verified against the live endpoint before this was written —
each one returns a 400 if ignored:

  • `temperature` is REJECTED ("Only the default (1) value is supported"), so it is never
    sent. The `temperature` argument is accepted for interface compatibility and dropped.
  • `max_tokens` is REJECTED — the parameter is `max_completion_tokens`.
  • `reasoning_effort` controls how much the model thinks. Fixed at settings.openai_reasoning_effort
    ("medium" by default).

`max_completion_tokens` covers reasoning tokens AND visible output, so a small budget can
be consumed entirely by reasoning and return an EMPTY message. A floor is enforced to stop
tiny callers (e.g. a 4-token classify) from silently getting nothing back.
"""

from typing import Optional, AsyncIterator, NoReturn

from loguru import logger

from app.llm.providers.base import LLMProvider, LLMResponse, ProviderType
from app.core.exceptions import LLMError, LLMRateLimitError, LLMTimeoutError
from app.config.settings import get_settings

# Reasoning tokens are billed against max_completion_tokens before a single visible token
# is produced. Measured: ~20 reasoning tokens for a trivial prompt at effort=medium, but a
# hard question can use far more — so keep a generous floor or short answers come back empty.
_MIN_COMPLETION_TOKENS = 2048


class OpenAIProvider(LLMProvider):
    """GPT reasoning models (gpt-5.6-sol) via the official OpenAI SDK."""

    provider_type = ProviderType.OPENAI

    def _get_client(self, api_key: str):
        try:
            from openai import AsyncOpenAI
            settings = get_settings()
            return AsyncOpenAI(
                api_key=api_key,
                timeout=float(getattr(settings, "openai_timeout_seconds", 300)),
            )
        except ImportError:
            raise LLMError(message="openai package not installed. Run: pip install openai")

    @staticmethod
    def _build_messages(prompt: str, system_instruction: Optional[str]) -> list[dict]:
        """Reasoning models take instructions in a `developer` message, not `system`."""
        messages: list[dict] = []
        if system_instruction:
            messages.append({"role": "developer", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})
        return messages

    @staticmethod
    def _completion_tokens(max_tokens: int) -> int:
        return max(int(max_tokens or 0), _MIN_COMPLETION_TOKENS)

    async def generate(
        self,
        api_key: str,
        prompt: str,
        model: str,
        system_instruction: Optional[str] = None,
        temperature: float = 0.3,      # accepted for interface parity; NEVER sent (400)
        max_tokens: int = 4096,
    ) -> LLMResponse:
        client = self._get_client(api_key)
        settings = get_settings()

        try:
            response = await client.chat.completions.create(
                model=model,
                messages=self._build_messages(prompt, system_instruction),
                max_completion_tokens=self._completion_tokens(max_tokens),
                reasoning_effort=getattr(settings, "openai_reasoning_effort", "medium"),
            )

            content = response.choices[0].message.content
            if not content:
                # Almost always means reasoning consumed the whole token budget.
                raise LLMError(message="OpenAI returned an empty response")

            usage = None
            if response.usage:
                usage = {
                    "prompt_tokens": response.usage.prompt_tokens,
                    "completion_tokens": response.usage.completion_tokens,
                    "total_tokens": response.usage.total_tokens,
                }

            logger.debug(
                f"✅ OpenAI response — model={model}, "
                f"tokens={usage['total_tokens'] if usage else '?'}"
            )
            return LLMResponse(
                content=content, provider=ProviderType.OPENAI, model=model, usage=usage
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
        temperature: float = 0.3,      # see generate()
        max_tokens: int = 4096,
    ) -> AsyncIterator[str]:
        client = self._get_client(api_key)
        settings = get_settings()

        try:
            stream = await client.chat.completions.create(
                model=model,
                messages=self._build_messages(prompt, system_instruction),
                max_completion_tokens=self._completion_tokens(max_tokens),
                reasoning_effort=getattr(settings, "openai_reasoning_effort", "medium"),
                stream=True,
            )
            async for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content

        except Exception as e:
            logger.error(f"OpenAI streaming failed: {e}")
            self._handle_error(e)

    def validate_key(self, api_key: str) -> bool:
        """OpenAI keys look like sk-… (project keys are sk-proj-…)."""
        return bool(api_key and api_key.startswith("sk-") and len(api_key) > 20)

    @staticmethod
    def _handle_error(e: Exception) -> NoReturn:
        """Map OpenAI-client exceptions to our hierarchy."""
        error_str = str(e).lower()
        if "429" in error_str or "rate" in error_str or "quota" in error_str or "overloaded" in error_str:
            raise LLMRateLimitError()
        if "timeout" in error_str or "deadline" in error_str or "timed out" in error_str:
            raise LLMTimeoutError(timeout=60)
        raise LLMError(message=f"OpenAI generation failed: {str(e)}", detail=str(e))
