"""
LLM Gateway — unified interface to all LLM providers with automatic
key rotation and failover.

This is the single entry point for ALL LLM calls in the application.
It replaces direct GeminiClient usage and provides:
  - Round-robin key rotation across 21 API keys
  - Automatic failover: Gemini → Groq → OpenRouter
  - Rate-limit cooldown per key (60s default)
  - Retry with next key on failure
  - Health monitoring for all providers

Usage:
    gateway = LLMGateway.get_instance()
    response = await gateway.generate(prompt="Hello", system_instruction="Be helpful")
    # OR streaming:
    async for chunk in gateway.generate_stream(prompt="Hello"):
        print(chunk)
"""

import asyncio
import time
from typing import Optional, AsyncIterator

from loguru import logger

from app.config.settings import get_settings
from app.llm.key_pool import KeyPool
from app.llm.providers.base import LLMProvider, LLMResponse, ProviderType
from app.llm.providers.gemini import GeminiProvider
from app.llm.providers.groq import GroqProvider
from app.llm.providers.openrouter import OpenRouterProvider
from app.llm.providers.nvidia import NvidiaProvider
from app.llm.providers.bedrock import BedrockProvider
from app.llm.providers.claude import AnthropicProvider
from app.llm.providers.openai_sol import OpenAIProvider
from app.llm.circuit_breaker import CircuitBreaker, CircuitState
from app.llm.task_router import TaskType, resolve_model, effort_for_task
from app.llm.metrics import MetricsCollector
from app.core.exceptions import LLMError, LLMRateLimitError


class LLMGateway:
    """
    Unified LLM Gateway with multi-provider failover.

    Singleton — initialized once, reused across the entire application.
    On each LLM call, the gateway:
      1. Gets the next available key from the KeyPool
      2. Dispatches to the appropriate provider
      3. On success → reports success to the pool
      4. On rate-limit → reports to pool, retries with next key
      5. Repeats up to max_retries times
    """

    _instance: Optional["LLMGateway"] = None

    def __new__(cls) -> "LLMGateway":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True

        self.settings = get_settings()

        # Hard per-call timeout (seconds). A provider that stalls past this is
        # cancelled and treated as a failure, so the gateway fails over to the
        # next key/provider instead of hanging the request forever.
        self._request_timeout = getattr(self.settings, "llm_request_timeout_seconds", 90)

        # Initialize providers
        self._providers: dict[ProviderType, LLMProvider] = {
            ProviderType.GEMINI: GeminiProvider(),
            ProviderType.GROQ: GroqProvider(),
            ProviderType.OPENROUTER: OpenRouterProvider(),
            ProviderType.NVIDIA: NvidiaProvider(),
            ProviderType.BEDROCK: BedrockProvider(),
            ProviderType.ANTHROPIC: AnthropicProvider(),
            ProviderType.OPENAI: OpenAIProvider(),
        }

        # Initialize key pool
        self._key_pool = self._build_key_pool()

        # Initialize circuit breakers (one per provider)
        self._breakers: dict[ProviderType, CircuitBreaker] = {
            ProviderType.GEMINI: CircuitBreaker(name="gemini"),
            ProviderType.GROQ: CircuitBreaker(name="groq"),
            ProviderType.OPENROUTER: CircuitBreaker(name="openrouter"),
            ProviderType.NVIDIA: CircuitBreaker(name="nvidia"),
            ProviderType.BEDROCK: CircuitBreaker(name="bedrock"),
            ProviderType.ANTHROPIC: CircuitBreaker(name="anthropic"),
            ProviderType.OPENAI: CircuitBreaker(name="openai"),
        }

        # Initialize metrics collector
        self._metrics = MetricsCollector.get_instance()

        logger.info(
            f"🌐 LLM Gateway initialized — "
            f"{self._key_pool.total_keys} keys across "
            f"{len(self._providers)} providers "
            f"(circuit breakers + metrics enabled)"
        )

    @staticmethod
    def _safe_override(model_override: Optional[str], provider: ProviderType,
                       default_model: str) -> str:
        """Apply `model_override` ONLY when it belongs to the provider being called.

        model_override carries a concrete model id (e.g. 'claude-opus-4-8'). Providers
        are separate vendors: sending a Claude id to Gemini or Groq is a hard 400. That
        would turn failover into a guaranteed failure exactly when the primary is down.
        So an override from a different vendor is dropped and the provider's own model
        is used.
        """
        if not model_override:
            return default_model
        owner = LLMGateway._override_owner(model_override)
        if owner is None or owner == provider:
            return model_override            # same vendor, or an id we don't attribute
        logger.debug(f"dropping cross-vendor override {model_override!r} for {provider.value}")
        return default_model

    @staticmethod
    def _override_owner(model_override: Optional[str]) -> Optional[ProviderType]:
        """Which provider a concrete model id belongs to (None = unattributable)."""
        m = (model_override or "").lower()
        if m.startswith("claude"):
            return ProviderType.ANTHROPIC
        if m.startswith("gpt"):
            return ProviderType.OPENAI
        return None

    def _preferred_provider_for(self, model_override: Optional[str]) -> Optional[ProviderType]:
        """The provider a model_override should be SENT to, if it's usable right now.

        Picking the tier is only half the job: the gateway otherwise round-robins by
        priority order, so a Claude id could land on a different provider and get
        swapped back by _safe_override — i.e. the selected model would silently not run.
        Returns None when that vendor has no keys or its breaker is open, letting the
        normal failover path take over.
        """
        owner = self._override_owner(model_override)
        if owner is None:
            return None
        pool = self._key_pool._pools.get(owner)
        if not pool or not pool.has_available_keys:
            return None
        breaker = self._breakers.get(owner)
        if breaker and not breaker.is_allowed:
            return None
        return owner

    def _build_key_pool(self) -> KeyPool:
        """Build the key pool from settings."""
        # Parse provider priority
        priority_str = getattr(self.settings, "llm_provider_priority", "gemini,groq,openrouter")
        priority = []
        for p in priority_str.split(","):
            p = p.strip().lower()
            if p == "gemini":
                priority.append(ProviderType.GEMINI)
            elif p == "groq":
                priority.append(ProviderType.GROQ)
            elif p == "openrouter":
                priority.append(ProviderType.OPENROUTER)
            elif p == "nvidia":
                priority.append(ProviderType.NVIDIA)
            elif p == "bedrock":
                priority.append(ProviderType.BEDROCK)
            elif p == "anthropic":
                priority.append(ProviderType.ANTHROPIC)
            elif p in ("openai", "gpt", "sol"):
                priority.append(ProviderType.OPENAI)

        # Kill-switch: LLM_USE_CLAUDE=true forces anthropic-only, bypassing the (possibly
        # stale, OS-env-cached) LLM_PROVIDER_PRIORITY. This new var is read straight from
        # .env, so it flips the whole app to Claude on a `docker restart` alone.
        if getattr(self.settings, "llm_use_claude", False) and getattr(self.settings, "claude_api_key", "").strip():
            priority = [ProviderType.ANTHROPIC]

        cooldown = getattr(self.settings, "llm_key_cooldown_seconds", 60)

        pool = KeyPool(cooldown_seconds=cooldown, provider_priority=priority)

        # LLM_PROVIDER_PRIORITY is the AUTHORITATIVE ALLOWLIST: a provider is only
        # registered if it appears there. This makes it a true single-source-of-truth
        # switch — e.g. `LLM_PROVIDER_PRIORITY=bedrock` means EVERY call goes to
        # Bedrock and no other provider is ever used, even if its keys are present in
        # .env (they're simply ignored). Add a provider back to the list to re-enable it.
        allow = set(priority)

        # Register Gemini keys
        gemini_keys = self._collect_keys("gemini_api_key")
        if gemini_keys and ProviderType.GEMINI in allow:
            pool.add_provider(
                ProviderType.GEMINI,
                self.settings.gemini_model,
                gemini_keys,
            )

        # Register Groq keys
        groq_keys = self._collect_keys("groq_api_key")
        groq_model = getattr(self.settings, "groq_model", "llama-3.3-70b-versatile")
        if groq_keys and ProviderType.GROQ in allow:
            pool.add_provider(ProviderType.GROQ, groq_model, groq_keys)

        # Register OpenRouter keys
        openrouter_keys = self._collect_keys("openrouter_api_key")
        openrouter_model = getattr(
            self.settings, "openrouter_model", "google/gemma-4-31b-it:free"
        )
        if openrouter_keys and ProviderType.OPENROUTER in allow:
            pool.add_provider(ProviderType.OPENROUTER, openrouter_model, openrouter_keys)

        # Register NVIDIA key
        nvidia_key = getattr(self.settings, "nvidia_api_key", "")
        nvidia_model = getattr(self.settings, "nvidia_model", "deepseek-ai/deepseek-v4-flash")
        if nvidia_key and nvidia_key.strip() and ProviderType.NVIDIA in allow:
            pool.add_provider(ProviderType.NVIDIA, nvidia_model, [nvidia_key.strip()])

        # Register Bedrock (uses IAM credentials via boto3, not API keys)
        # We pass a dummy key string to satisfy the KeyPool interface.
        bedrock_model = getattr(self.settings, "bedrock_model_id", "")
        aws_key = getattr(self.settings, "aws_access_key_id", "")
        if bedrock_model and aws_key and aws_key.strip() and ProviderType.BEDROCK in allow:
            pool.add_provider(ProviderType.BEDROCK, bedrock_model, ["bedrock-iam"])

        # Register Anthropic (Claude via OpenAI-compatible endpoint). One model for
        # everything — set LLM_PROVIDER_PRIORITY=anthropic + CLAUDE_API_KEY to switch.
        claude_key = getattr(self.settings, "claude_api_key", "")
        anthropic_model = getattr(self.settings, "anthropic_model", "claude-opus-4-8")
        if claude_key and claude_key.strip() and ProviderType.ANTHROPIC in allow:
            pool.add_provider(ProviderType.ANTHROPIC, anthropic_model, [claude_key.strip()])

        # Register OpenAI (GPT reasoning models). Set LLM_PROVIDER_PRIORITY=openai
        # + GPT_SOL_API_KEY to route the whole app here.
        openai_key = getattr(self.settings, "gpt_sol_api_key", "")
        openai_model = getattr(self.settings, "openai_model", "gpt-5.6-sol")
        if openai_key and openai_key.strip() and ProviderType.OPENAI in allow:
            pool.add_provider(ProviderType.OPENAI, openai_model, [openai_key.strip()])

        return pool

    def _collect_keys(self, prefix: str) -> list[str]:
        """
        Collect API keys from settings.

        Checks for:
          - {prefix}1, {prefix}2, ... {prefix}7  (numbered keys)
          - {prefix} (single legacy key, e.g. GEMINI_API_KEY)
        """
        keys = []

        # Check numbered keys: gemini_api_key1, gemini_api_key2, etc.
        for i in range(1, 8):
            attr = f"{prefix}{i}"
            val = getattr(self.settings, attr, "")
            if val and val.strip():
                keys.append(val.strip())

        # Fallback: check the un-numbered key (backward compat)
        if not keys:
            val = getattr(self.settings, prefix, "")
            if val and val.strip():
                keys.append(val.strip())

        return keys

    def _reasoning_kwargs(self, provider_type: ProviderType, task_type: Optional[TaskType]) -> dict:
        """Reasoning-effort kwarg for the provider call — only Bedrock (gpt-oss) uses it;
        every other provider gets an empty dict so its signature is untouched."""
        if provider_type != ProviderType.BEDROCK:
            return {}
        # Honor the Settings-UI override (mtime-cached, cheap on this hot path).
        from app.config.runtime_config import get_runtime_config
        base = get_runtime_config().get(
            "bedrock_reasoning_effort", self.settings.bedrock_reasoning_effort)
        return {"reasoning_effort": effort_for_task(task_type, base)}

    async def generate(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        task_type: Optional[TaskType] = None,
        model_override: Optional[str] = None,
    ) -> str:
        """
        Generate a response using the next available LLM key/provider.
        If task_type is provided, tries preferred providers first,
        then falls back to round-robin across all providers.
        Args:
            prompt: User prompt / full prompt with context.
            system_instruction: Optional system message.
            temperature: Override temperature (uses provider default if None).
            max_tokens: Override max tokens (uses provider default if None).
            task_type: Optional task category for model routing.
        Returns:
            Generated text string.
        Raises:
            LLMError: If all retries are exhausted.
        """
        max_retries = getattr(self.settings, "llm_max_retries_per_request", 5)
        temp = temperature if temperature is not None else self.settings.gemini_temperature
        tokens = max_tokens if max_tokens is not None else self.settings.gemini_max_tokens
        last_error = None

        # ── Phase 1: Try preferred providers for this task type ────────────
        preferences = resolve_model(task_type)
        for pref in preferences:
            key_state = None  # reset each iteration — prevents stale value leaking into except handlers
            try:
                pool = self._key_pool._pools.get(pref.provider)
                if not pool or not pool.has_available_keys:
                    continue

                breaker = self._breakers.get(pref.provider)
                if breaker and not breaker.is_allowed:
                    continue

                # Get a key from the preferred provider
                key_state = pool.get_available_key()
                if not key_state:
                    continue

                provider = self._providers[pref.provider]
                self._metrics.record_request(pref.provider.value)

                t0 = time.perf_counter()

                response = await asyncio.wait_for(
                    provider.generate(
                        api_key=key_state.key,
                        prompt=prompt,
                        model=self._safe_override(model_override, pref.provider, pref.model),
                        system_instruction=system_instruction,
                        temperature=temp,
                        max_tokens=tokens,
                        **self._reasoning_kwargs(pref.provider, task_type),
                    ),
                    timeout=self._request_timeout,
                )

                latency_ms = (time.perf_counter() - t0) * 1000
                await self._key_pool.report_success(pref.provider, key_state.key)
                self._metrics.record_success(pref.provider.value, latency_ms, self._usage_tokens(response))
                if breaker:
                    breaker.record_success()

                logger.debug(
                    f"✅ LLM response via {pref.provider.value} "
                    f"[task={task_type.value if task_type else 'none'}] "
                    f"(preferred, {latency_ms:.0f}ms)"
                )
                return response.content

            except LLMRateLimitError:
                logger.warning(
                    f"🔄 Rate limit on preferred {pref.provider.value} — trying next"
                )
                if key_state is not None:
                    await self._key_pool.report_rate_limit(pref.provider, key_state.key)
                self._metrics.record_rate_limit(pref.provider.value)
                if breaker:
                    breaker.record_failure()
                last_error = LLMRateLimitError()

            except (LLMError, Exception) as e:
                logger.debug(
                    f"⚠️ Preferred {pref.provider.value} failed: {str(e)[:80]}"
                )
                if key_state is not None:
                    await self._key_pool.report_error(pref.provider, key_state.key)
                last_error = e if isinstance(e, LLMError) else LLMError(
                    message=f"LLM generation failed: {str(e)}", detail=str(e)
                )

        # ── Phase 2: Fallback to round-robin (existing logic) ─────────────
        for attempt in range(max_retries):
            # Bound BEFORE the try: get_next_key() can itself raise (e.g. every key on
            # cooldown). The except handlers below report failures against these names,
            # so leaving them unbound turned the REAL provider error into a confusing
            # "cannot access local variable 'provider_type'" UnboundLocalError and hid
            # the cause. Claude never surfaced this because its key never cooled down.
            provider_type = api_key = breaker = None
            try:
                # An explicit model_override names a vendor — send it THERE, else the
                # round-robin could hand a Claude id to another vendor and the
                # safety guard would silently swap the model back.
                _forced = self._preferred_provider_for(model_override)
                if _forced is not None:
                    try:
                        provider_type, api_key, model = await self._key_pool.get_next_key_for(_forced)
                    except Exception:
                        # That vendor ran out mid-flight — fall back to normal rotation
                        # (the override is then dropped by _safe_override, not sent astray).
                        provider_type, api_key, model = await self._key_pool.get_next_key()
                else:
                    provider_type, api_key, model = await self._key_pool.get_next_key()

                # Circuit breaker check
                breaker = self._breakers.get(provider_type)
                if breaker and not breaker.is_allowed:
                    logger.debug(f"⛔ Circuit breaker OPEN for {provider_type.value}, skipping")
                    continue

                provider = self._providers[provider_type]
                self._metrics.record_request(provider_type.value)

                t0 = time.perf_counter()

                response = await asyncio.wait_for(
                    provider.generate(
                        api_key=api_key,
                        prompt=prompt,
                        model=self._safe_override(model_override, provider_type, model),
                        system_instruction=system_instruction,
                        temperature=temp,
                        max_tokens=tokens,
                        **self._reasoning_kwargs(provider_type, task_type),
                    ),
                    timeout=self._request_timeout,
                )

                latency_ms = (time.perf_counter() - t0) * 1000

                await self._key_pool.report_success(provider_type, api_key)
                self._metrics.record_success(provider_type.value, latency_ms)
                if breaker:
                    breaker.record_success()

                logger.debug(
                    f"✅ LLM response via {provider_type.value} "
                    f"(attempt {attempt + 1}, {latency_ms:.0f}ms)"
                )
                return response.content

            except LLMRateLimitError:
                logger.warning(
                    f"🔄 Rate limit on attempt {attempt + 1}/{max_retries} — "
                    f"rotating to next key"
                )
                if provider_type is not None:
                    await self._key_pool.report_rate_limit(provider_type, api_key)
                    self._metrics.record_rate_limit(provider_type.value)
                if breaker:
                    breaker.record_failure()
                last_error = LLMRateLimitError()

            except LLMError as e:
                logger.warning(
                    f"⚠️ LLM error on attempt {attempt + 1}/{max_retries}: {e.message}"
                )
                if provider_type is not None:
                    await self._key_pool.report_error(provider_type, api_key)
                    self._metrics.record_failure(provider_type.value)
                if breaker:
                    breaker.record_failure()
                last_error = e

            except Exception as e:
                logger.error(
                    f"❌ Unexpected error on attempt {attempt + 1}/{max_retries}: {e}"
                )
                if provider_type is not None:
                    await self._key_pool.report_error(provider_type, api_key)
                    self._metrics.record_failure(provider_type.value)
                if breaker:
                    breaker.record_failure()
                last_error = LLMError(
                    message=f"LLM generation failed: {str(e)}", detail=str(e)
                )

        # All retries exhausted — try graceful fallback to cache
        raise last_error or LLMError(
            message="All LLM retries exhausted",
            detail=f"Tried {max_retries} keys across all providers",
        )

    async def generate_full(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        task_type: Optional[TaskType] = None,
        model_override: Optional[str] = None,
    ) -> "LLMResponse":
        """
        Like generate(), but returns the full LLMResponse with provider/model metadata.

        Used by agents that need to know which provider served the request
        (e.g. for enhanced thinking trace).

        Returns:
            LLMResponse with content, provider, model, and usage.
        """
        max_retries = getattr(self.settings, "llm_max_retries_per_request", 5)
        temp = temperature if temperature is not None else self.settings.gemini_temperature
        tokens = max_tokens if max_tokens is not None else self.settings.gemini_max_tokens
        last_error = None

        # Phase 1: Try preferred providers
        preferences = resolve_model(task_type)
        for pref in preferences:
            key_state = None  # reset each iteration — prevents stale value leaking into except handlers
            try:
                pool = self._key_pool._pools.get(pref.provider)
                if not pool or not pool.has_available_keys:
                    continue
                breaker = self._breakers.get(pref.provider)
                if breaker and not breaker.is_allowed:
                    continue
                key_state = pool.get_available_key()
                if not key_state:
                    continue

                provider = self._providers[pref.provider]
                self._metrics.record_request(pref.provider.value)
                t0 = time.perf_counter()

                response = await asyncio.wait_for(
                    provider.generate(
                        api_key=key_state.key, prompt=prompt, model=self._safe_override(model_override, pref.provider, pref.model),
                        system_instruction=system_instruction,
                        temperature=temp, max_tokens=tokens,
                        **self._reasoning_kwargs(pref.provider, task_type),
                    ),
                    timeout=self._request_timeout,
                )
                latency_ms = (time.perf_counter() - t0) * 1000
                await self._key_pool.report_success(pref.provider, key_state.key)
                self._metrics.record_success(pref.provider.value, latency_ms, self._usage_tokens(response))
                if breaker:
                    breaker.record_success()
                return response

            except (LLMRateLimitError, LLMError, Exception) as e:
                if isinstance(e, LLMRateLimitError) and key_state is not None:
                    await self._key_pool.report_rate_limit(pref.provider, key_state.key)
                elif key_state is not None:
                    await self._key_pool.report_error(pref.provider, key_state.key)
                if breaker:
                    breaker.record_failure()
                last_error = e

        # Phase 2: Fallback to round-robin
        for attempt in range(max_retries):
            # Bound BEFORE the try: get_next_key() can itself raise (e.g. every key on
            # cooldown). The except handlers below report failures against these names,
            # so leaving them unbound turned the REAL provider error into a confusing
            # "cannot access local variable 'provider_type'" UnboundLocalError and hid
            # the cause. Claude never surfaced this because its key never cooled down.
            provider_type = api_key = breaker = None
            try:
                # An explicit model_override names a vendor — send it THERE, else the
                # round-robin could hand a Claude id to another vendor and the
                # safety guard would silently swap the model back.
                _forced = self._preferred_provider_for(model_override)
                if _forced is not None:
                    try:
                        provider_type, api_key, model = await self._key_pool.get_next_key_for(_forced)
                    except Exception:
                        # That vendor ran out mid-flight — fall back to normal rotation
                        # (the override is then dropped by _safe_override, not sent astray).
                        provider_type, api_key, model = await self._key_pool.get_next_key()
                else:
                    provider_type, api_key, model = await self._key_pool.get_next_key()
                breaker = self._breakers.get(provider_type)
                if breaker and not breaker.is_allowed:
                    continue

                provider = self._providers[provider_type]
                self._metrics.record_request(provider_type.value)
                t0 = time.perf_counter()

                response = await asyncio.wait_for(
                    provider.generate(
                        api_key=api_key, prompt=prompt, model=self._safe_override(model_override, provider_type, model),
                        system_instruction=system_instruction,
                        temperature=temp, max_tokens=tokens,
                        **self._reasoning_kwargs(provider_type, task_type),
                    ),
                    timeout=self._request_timeout,
                )
                latency_ms = (time.perf_counter() - t0) * 1000
                await self._key_pool.report_success(provider_type, api_key)
                self._metrics.record_success(provider_type.value, latency_ms)
                if breaker:
                    breaker.record_success()
                return response

            except LLMRateLimitError:
                if provider_type is not None:
                    await self._key_pool.report_rate_limit(provider_type, api_key)
                    self._metrics.record_rate_limit(provider_type.value)
                if breaker:
                    breaker.record_failure()
                last_error = LLMRateLimitError()
            except Exception as e:
                if provider_type is not None:
                    await self._key_pool.report_error(provider_type, api_key)
                    self._metrics.record_failure(provider_type.value)
                if breaker:
                    breaker.record_failure()
                last_error = LLMError(
                    message=f"LLM generation failed: {str(e)}", detail=str(e)
                )

        raise last_error or LLMError(
            message="All LLM retries exhausted",
            detail=f"Tried {max_retries} keys across all providers",
        )

    async def generate_stream(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        task_type: Optional[TaskType] = None,
        model_override: Optional[str] = None,
    ) -> AsyncIterator[str]:
        """
        Stream a response using the next available LLM key/provider.

        Phase 1: Try preferred providers for the given task_type.
        Phase 2: Fall back to round-robin across all providers.

        For streaming, we attempt to initiate the stream from each provider.
        If connection fails before any chunks are yielded, we try the next.
        Once streaming starts, we commit to that provider.

        Yields:
            Text chunks as they arrive from the API.
        """
        max_retries = getattr(self.settings, "llm_max_retries_per_request", 5)
        temp = temperature if temperature is not None else self.settings.gemini_temperature
        tokens = max_tokens if max_tokens is not None else self.settings.gemini_max_tokens

        # ── Phase 1: Try preferred providers for this task type ────────────
        preferences = resolve_model(task_type)
        for pref in preferences:
            key_state = None
            try:
                pool = self._key_pool._pools.get(pref.provider)
                if not pool or not pool.has_available_keys:
                    continue

                breaker = self._breakers.get(pref.provider)
                if breaker and not breaker.is_allowed:
                    continue

                key_state = pool.get_available_key()
                if not key_state:
                    continue

                provider = self._providers[pref.provider]
                self._metrics.record_request(pref.provider.value)

                t0 = time.perf_counter()

                logger.debug(
                    f"🌊 Streaming via {pref.provider.value} "
                    f"[task={task_type.value if task_type else 'none'}] "
                    f"(preferred)"
                )

                async for chunk in provider.generate_stream(
                    api_key=key_state.key,
                    prompt=prompt,
                    model=self._safe_override(model_override, pref.provider, pref.model),
                    system_instruction=system_instruction,
                    temperature=temp,
                    max_tokens=tokens,
                    **self._reasoning_kwargs(pref.provider, task_type),
                ):
                    yield chunk

                # Stream completed successfully
                latency_ms = (time.perf_counter() - t0) * 1000
                await self._key_pool.report_success(pref.provider, key_state.key)
                self._metrics.record_success(pref.provider.value, latency_ms)
                if breaker:
                    breaker.record_success()

                logger.debug(
                    f"✅ Stream complete via {pref.provider.value} "
                    f"[task={task_type.value if task_type else 'none'}] "
                    f"(preferred, {latency_ms:.0f}ms)"
                )
                return

            except LLMRateLimitError:
                logger.warning(
                    f"🔄 Rate limit on preferred stream {pref.provider.value} — trying next"
                )
                if key_state is not None:
                    await self._key_pool.report_rate_limit(pref.provider, key_state.key)
                self._metrics.record_rate_limit(pref.provider.value)
                if breaker:
                    breaker.record_failure()

            except Exception as e:
                logger.debug(
                    f"⚠️ Preferred stream {pref.provider.value} failed: {str(e)[:80]}"
                )
                if key_state is not None:
                    await self._key_pool.report_error(pref.provider, key_state.key)
                self._metrics.record_failure(pref.provider.value)
                if breaker:
                    breaker.record_failure()

        # ── Phase 2: Fallback to round-robin (existing logic) ─────────────
        for attempt in range(max_retries):
            # Bound BEFORE the try: get_next_key() can itself raise (e.g. every key on
            # cooldown). The except handlers below report failures against these names,
            # so leaving them unbound turned the REAL provider error into a confusing
            # "cannot access local variable 'provider_type'" UnboundLocalError and hid
            # the cause. Claude never surfaced this because its key never cooled down.
            provider_type = api_key = breaker = None
            try:
                # An explicit model_override names a vendor — send it THERE, else the
                # round-robin could hand a Claude id to another vendor and the
                # safety guard would silently swap the model back.
                _forced = self._preferred_provider_for(model_override)
                if _forced is not None:
                    try:
                        provider_type, api_key, model = await self._key_pool.get_next_key_for(_forced)
                    except Exception:
                        # That vendor ran out mid-flight — fall back to normal rotation
                        # (the override is then dropped by _safe_override, not sent astray).
                        provider_type, api_key, model = await self._key_pool.get_next_key()
                else:
                    provider_type, api_key, model = await self._key_pool.get_next_key()

                # Circuit breaker check
                breaker = self._breakers.get(provider_type)
                if breaker and not breaker.is_allowed:
                    logger.debug(f"⛔ Circuit breaker OPEN for {provider_type.value}, skipping (stream)")
                    continue

                provider = self._providers[provider_type]
                self._metrics.record_request(provider_type.value)

                t0 = time.perf_counter()

                logger.debug(
                    f"🌊 Streaming via {provider_type.value} "
                    f"(round-robin, attempt {attempt + 1})"
                )

                async for chunk in provider.generate_stream(
                    api_key=api_key,
                    prompt=prompt,
                    model=self._safe_override(model_override, provider_type, model),
                    system_instruction=system_instruction,
                    temperature=temp,
                    max_tokens=tokens,
                    **self._reasoning_kwargs(provider_type, task_type),
                ):
                    yield chunk

                # Stream completed successfully
                latency_ms = (time.perf_counter() - t0) * 1000
                await self._key_pool.report_success(provider_type, api_key)
                self._metrics.record_success(provider_type.value, latency_ms)
                if breaker:
                    breaker.record_success()
                return

            except LLMRateLimitError:
                logger.warning(
                    f"🔄 Rate limit on stream attempt {attempt + 1} — rotating"
                )
                if provider_type is not None:
                    await self._key_pool.report_rate_limit(provider_type, api_key)
                    self._metrics.record_rate_limit(provider_type.value)
                if breaker:
                    breaker.record_failure()

            except Exception as e:
                logger.warning(
                    f"⚠️ Stream error on attempt {attempt + 1}: {e}"
                )
                if provider_type is not None:
                    await self._key_pool.report_error(provider_type, api_key)
                    self._metrics.record_failure(provider_type.value)
                if breaker:
                    breaker.record_failure()

        raise LLMError(
            message="Streaming failed after all retries",
            detail=f"Tried {len(preferences)} preferred + {max_retries} round-robin keys",
        )

    @property
    def is_available(self) -> bool:
        """Check if at least one LLM key is available."""
        return self._key_pool.available_keys > 0

    @property
    def total_keys(self) -> int:
        """Total registered keys across all providers."""
        return self._key_pool.total_keys

    def get_health_status(self) -> dict:
        """Get detailed health status with circuit breaker info."""
        pool_health = self._key_pool.get_health_status()

        # Enrich with circuit breaker status
        for ptype, breaker in self._breakers.items():
            pname = ptype.value
            if pname in pool_health:
                pool_health[pname]["circuit_breaker"] = breaker.get_status()

                # Check if circuit breaker should trip based on key cooldowns
                available = pool_health[pname].get("available_keys", 0)
                total = pool_health[pname].get("total_keys", 0)
                breaker.check_cooldown_ratio(available, total)

        return {
            "total_keys": self._key_pool.total_keys,
            "available_keys": self._key_pool.available_keys,
            "providers": pool_health,
        }

    def get_metrics(self) -> dict:
        """Get performance metrics for all providers."""
        return self._metrics.get_metrics()

    @staticmethod
    def _usage_tokens(response) -> int:
        """Extract total token usage from a provider response, if available."""
        usage = getattr(response, "usage", None)
        if isinstance(usage, dict):
            total = usage.get("total_tokens")
            if total:
                return int(total)
            return int(usage.get("prompt_tokens", 0)) + int(usage.get("completion_tokens", 0))
        return 0

    @classmethod
    def get_instance(cls) -> "LLMGateway":
        """Get or create the singleton instance."""
        return cls()

    @classmethod
    def reset(cls) -> None:
        """Reset the singleton (for testing)."""
        cls._instance = None
