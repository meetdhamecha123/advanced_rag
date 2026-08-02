"""
Key Pool — manages API keys across all LLM providers with round-robin
rotation and automatic cooldown on rate limits.

Algorithm:
  1. Keys are organized by provider: {gemini: [k1,k2,...], groq: [...], ...}
  2. Within each provider, keys rotate round-robin.
  3. On 429/rate-limit, the key gets a cooldown (default 60s).
  4. If all keys in a provider are on cooldown, skip to the next provider.
  5. If ALL 21 keys across ALL providers are on cooldown → raise error.

Thread-safety: Uses asyncio.Lock for safe concurrent access.
"""

import asyncio
import time
from dataclasses import dataclass, field
from typing import Optional

from loguru import logger

from app.llm.providers.base import ProviderType


@dataclass
class KeyState:
    """Tracks the state of a single API key."""
    key: str
    provider: ProviderType
    cooldown_until: float = 0.0      # Unix timestamp — key available after this
    last_used: float = 0.0           # Unix timestamp — last successful use
    total_requests: int = 0          # Total requests made with this key
    total_errors: int = 0            # Total errors (for monitoring)
    consecutive_errors: int = 0      # Consecutive errors (for circuit breaking)

    @property
    def is_available(self) -> bool:
        """Check if this key is currently usable (not on cooldown)."""
        return time.time() >= self.cooldown_until

    @property
    def cooldown_remaining(self) -> float:
        """Seconds remaining on cooldown, or 0 if available."""
        return max(0.0, self.cooldown_until - time.time())


@dataclass
class ProviderPool:
    """A pool of keys for a single provider with round-robin index."""
    provider: ProviderType
    model: str
    keys: list[KeyState] = field(default_factory=list)
    _index: int = 0  # Round-robin pointer

    @property
    def has_available_keys(self) -> bool:
        """Check if at least one key is available."""
        return any(k.is_available for k in self.keys)

    @property
    def available_count(self) -> int:
        """Count of currently available keys."""
        return sum(1 for k in self.keys if k.is_available)

    @property
    def total_count(self) -> int:
        """Total keys in this pool."""
        return len(self.keys)

    def get_available_key(self) -> Optional["KeyState"]:
        """
        Get the next available key from this specific provider (for task routing).

        Used by the gateway's preferred-provider logic to pull a key from a
        chosen provider instead of going through global round-robin.

        Returns:
            A KeyState if an available key exists, otherwise None.
        """
        for _ in range(self.total_count):
            key_state = self.keys[self._index]
            self._index = (self._index + 1) % self.total_count
            if key_state.is_available:
                key_state.last_used = time.time()
                key_state.total_requests += 1
                return key_state
        return None


class KeyPool:
    """
    Manages API keys across multiple LLM providers with round-robin
    rotation and automatic cooldown on rate limits.

    Usage:
        pool = KeyPool(cooldown_seconds=60)
        pool.add_provider(ProviderType.GEMINI, "gemini-2.5-flash", [key1, key2, ...])
        pool.add_provider(ProviderType.GROQ, "llama-3.3-70b-versatile", [key1, key2, ...])

        provider_type, key, model = await pool.get_next_key()
        # ... use key ...
        await pool.report_success(provider_type, key)
        # OR on rate limit:
        await pool.report_rate_limit(provider_type, key)
    """

    def __init__(
        self,
        cooldown_seconds: int = 60,
        provider_priority: Optional[list[ProviderType]] = None,
    ):
        self._pools: dict[ProviderType, ProviderPool] = {}
        self._priority: list[ProviderType] = provider_priority or [
            ProviderType.GEMINI,
            ProviderType.GROQ,
            ProviderType.OPENROUTER,
        ]
        self._cooldown_seconds = cooldown_seconds
        self._lock = asyncio.Lock()

    def add_provider(
        self,
        provider: ProviderType,
        model: str,
        api_keys: list[str],
    ) -> None:
        """
        Register a provider with its API keys.

        Args:
            provider: Provider type (GEMINI, GROQ, OPENROUTER).
            model: Default model for this provider.
            api_keys: List of API keys (already validated/filtered).
        """
        if not api_keys:
            logger.debug(f"No keys for {provider.value} — skipping")
            return

        key_states = [
            KeyState(key=k, provider=provider)
            for k in api_keys
        ]

        self._pools[provider] = ProviderPool(
            provider=provider,
            model=model,
            keys=key_states,
        )

        logger.info(
            f"🔑 Registered {len(api_keys)} keys for {provider.value} "
            f"(model: {model})"
        )

    async def get_next_key(self) -> tuple[ProviderType, str, str]:
        """
        Get the next available API key using round-robin with failover.

        Returns:
            Tuple of (provider_type, api_key, model).

        Raises:
            LLMError: If all keys across all providers are on cooldown.
        """
        async with self._lock:
            # Try providers in priority order
            for provider_type in self._priority:
                pool = self._pools.get(provider_type)
                if not pool or not pool.keys:
                    continue

                if not pool.has_available_keys:
                    logger.debug(
                        f"⏳ All {pool.total_count} keys for {provider_type.value} "
                        f"on cooldown — trying next provider"
                    )
                    continue

                # Round-robin within this provider
                start_index = pool._index
                for _ in range(pool.total_count):
                    key_state = pool.keys[pool._index]
                    pool._index = (pool._index + 1) % pool.total_count

                    if key_state.is_available:
                        key_state.last_used = time.time()
                        key_state.total_requests += 1

                        logger.debug(
                            f"🔑 Using {provider_type.value} key #{pool._index} "
                            f"(request #{key_state.total_requests})"
                        )
                        return (provider_type, key_state.key, pool.model)

            # All keys exhausted
            self._log_pool_status()
            from app.core.exceptions import LLMError
            raise LLMError(
                message="All LLM API keys are on cooldown. Please wait and retry.",
                detail=self._get_status_detail(),
            )

    async def get_next_key_for(self, provider_type: ProviderType) -> tuple[ProviderType, str, str]:
        """Round-robin a key from ONE specific provider.

        Used when the caller pinned a concrete model id (model_override): the request
        must go to that model's own vendor, not to whoever is first in the priority
        list. Raises LLMError if that provider has no available key, so the caller can
        fall back to the normal cross-provider rotation.
        """
        async with self._lock:
            pool = self._pools.get(provider_type)
            if pool and pool.keys and pool.has_available_keys:
                for _ in range(pool.total_count):
                    key_state = pool.keys[pool._index]
                    pool._index = (pool._index + 1) % pool.total_count
                    if key_state.is_available:
                        key_state.last_used = time.time()
                        key_state.total_requests += 1
                        logger.debug(
                            f"🔑 Using {provider_type.value} key #{pool._index} "
                            f"(pinned model, request #{key_state.total_requests})"
                        )
                        return (provider_type, key_state.key, pool.model)
            from app.core.exceptions import LLMError
            raise LLMError(message=f"No available key for {provider_type.value}")

    async def report_success(self, provider: ProviderType, api_key: str) -> None:
        """Report a successful API call — resets consecutive error count."""
        async with self._lock:
            key_state = self._find_key(provider, api_key)
            if key_state:
                key_state.consecutive_errors = 0

    async def report_rate_limit(self, provider: ProviderType, api_key: str) -> None:
        """Report a 429/rate-limit — puts the key on cooldown."""
        async with self._lock:
            key_state = self._find_key(provider, api_key)
            if key_state:
                key_state.cooldown_until = time.time() + self._cooldown_seconds
                key_state.total_errors += 1
                key_state.consecutive_errors += 1

                pool = self._pools.get(provider)
                available = pool.available_count if pool else 0

                logger.warning(
                    f"⚠️ Rate limit on {provider.value} key — "
                    f"cooldown {self._cooldown_seconds}s "
                    f"({available} keys still available for {provider.value})"
                )

    async def report_error(self, provider: ProviderType, api_key: str) -> None:
        """Report a non-rate-limit error (shorter cooldown)."""
        async with self._lock:
            key_state = self._find_key(provider, api_key)
            if key_state:
                key_state.total_errors += 1
                key_state.consecutive_errors += 1

                # Short cooldown on non-rate-limit errors (5s)
                if key_state.consecutive_errors >= 3:
                    key_state.cooldown_until = time.time() + 5
                    logger.warning(
                        f"⚠️ {provider.value} key has {key_state.consecutive_errors} "
                        f"consecutive errors — 5s cooldown"
                    )

    def _find_key(
        self, provider: ProviderType, api_key: str
    ) -> Optional[KeyState]:
        """Find a KeyState by provider and key value."""
        pool = self._pools.get(provider)
        if not pool:
            return None
        for ks in pool.keys:
            if ks.key == api_key:
                return ks
        return None

    def _log_pool_status(self) -> None:
        """Log the current status of all key pools."""
        for ptype, pool in self._pools.items():
            available = pool.available_count
            total = pool.total_count
            logger.warning(
                f"  {ptype.value}: {available}/{total} keys available"
            )

    def _get_status_detail(self) -> str:
        """Get a human-readable status of all pools."""
        parts = []
        for ptype, pool in self._pools.items():
            available = pool.available_count
            total = pool.total_count

            # Find the soonest key to come off cooldown
            soonest = float("inf")
            for ks in pool.keys:
                if not ks.is_available and ks.cooldown_remaining < soonest:
                    soonest = ks.cooldown_remaining

            if soonest == float("inf"):
                soonest = 0

            parts.append(
                f"{ptype.value}: {available}/{total} available "
                f"(next key in {soonest:.0f}s)"
            )

        return " | ".join(parts)

    def get_health_status(self) -> dict:
        """Get health status for all providers (for monitoring endpoints)."""
        status = {}
        for ptype, pool in self._pools.items():
            key_statuses = []
            for i, ks in enumerate(pool.keys):
                key_statuses.append({
                    "index": i,
                    "available": ks.is_available,
                    "cooldown_remaining_s": round(ks.cooldown_remaining, 1),
                    "total_requests": ks.total_requests,
                    "total_errors": ks.total_errors,
                })

            status[ptype.value] = {
                "model": pool.model,
                "total_keys": pool.total_count,
                "available_keys": pool.available_count,
                "keys": key_statuses,
            }

        return status

    @property
    def total_keys(self) -> int:
        """Total number of keys across all providers."""
        return sum(p.total_count for p in self._pools.values())

    @property
    def available_keys(self) -> int:
        """Total available keys across all providers."""
        return sum(p.available_count for p in self._pools.values())
