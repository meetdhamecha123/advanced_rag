"""
Anthropic (Claude) Provider — via Anthropic's OpenAI-COMPATIBLE endpoint.

Deliberately uses the standard `openai` SDK pointed at Anthropic's OpenAI-compatible
base URL (https://api.anthropic.com/v1/) rather than the native `anthropic` SDK — so
switching the whole app to Claude is a drop-in that reuses the existing OpenAI-style
provider plumbing (same as NVIDIA / OpenRouter). No model routing, no thinking config:
one model (claude-opus-4-8) for every call, for a temporary "better output" trial.

Auth: CLAUDE_API_KEY from settings. Model: settings.anthropic_model.
"""

from typing import Optional, AsyncIterator, NoReturn

from loguru import logger

from app.llm.providers.base import LLMProvider, LLMResponse, ProviderType
from app.core.exceptions import LLMError, LLMRateLimitError, LLMTimeoutError
from app.config.settings import get_settings


class AnthropicProvider(LLMProvider):
    """Claude via the OpenAI-compatible endpoint (openai SDK + Anthropic base URL)."""

    provider_type = ProviderType.ANTHROPIC

    def _get_client(self, api_key: str):
        """Async OpenAI client aimed at Anthropic's OpenAI-compatible endpoint."""
        try:
            from openai import AsyncOpenAI
            settings = get_settings()
            return AsyncOpenAI(
                api_key=api_key,
                base_url=getattr(settings, "anthropic_base_url", "https://api.anthropic.com/v1/"),
                # Generous — Opus can take a while on large synthesis/reasoning outputs.
                timeout=float(getattr(settings, "anthropic_timeout_seconds", 300)),
            )
        except ImportError:
            raise LLMError(message="openai package not installed. Run: pip install openai")

    async def generate(
        self,
        api_key: str,
        prompt: str,
        model: str,
        system_instruction: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> LLMResponse:
        """Generate a full response from Claude (OpenAI-compatible chat.completions)."""
        client = self._get_client(api_key)

        messages = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        try:
            response = await client.chat.completions.create(
                model=model,
                messages=messages,
                # NOTE: `temperature` is DEPRECATED/rejected on claude-opus-4-8 (400) — even
                # via the OpenAI-compat endpoint — so we deliberately do NOT send it.
                # Anthropic requires a max_tokens; keep a sane floor so tiny callers
                # (e.g. a 4-token classify) still get a complete answer.
                max_tokens=max(int(max_tokens or 0), 512),
            )

            content = response.choices[0].message.content
            if not content:
                raise LLMError(message="Claude returned an empty response")

            usage = None
            if response.usage:
                usage = {
                    "prompt_tokens": response.usage.prompt_tokens,
                    "completion_tokens": response.usage.completion_tokens,
                    "total_tokens": response.usage.total_tokens,
                }

            logger.debug(f"✅ Claude response — model={model}, tokens={usage['total_tokens'] if usage else '?'}")
            return LLMResponse(content=content, provider=ProviderType.ANTHROPIC, model=model, usage=usage)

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
        """Stream a response from Claude token-by-token."""
        client = self._get_client(api_key)

        messages = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        try:
            stream = await client.chat.completions.create(
                model=model,
                messages=messages,
                # `temperature` is rejected on claude-opus-4-8 — omit it (see generate()).
                max_tokens=max(int(max_tokens or 0), 512),
                stream=True,
            )
            async for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content

        except Exception as e:
            logger.error(f"Claude streaming failed: {e}")
            self._handle_error(e)

    def validate_key(self, api_key: str) -> bool:
        """Anthropic keys look like sk-ant-…"""
        return bool(api_key and api_key.startswith("sk-ant-") and len(api_key) > 20)

    @staticmethod
    def _handle_error(e: Exception) -> NoReturn:
        """Map OpenAI-client exceptions to our hierarchy."""
        error_str = str(e).lower()
        if "429" in error_str or "rate" in error_str or "quota" in error_str or "overloaded" in error_str:
            raise LLMRateLimitError()
        if "timeout" in error_str or "deadline" in error_str or "timed out" in error_str:
            raise LLMTimeoutError(timeout=60)
        raise LLMError(message=f"Claude generation failed: {str(e)}", detail=str(e))
