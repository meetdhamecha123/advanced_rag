"""
LLM Metrics — tracks per-provider performance metrics for monitoring.

Collects:
  - Request counts, success/failure rates
  - Latency percentiles (p50, p95, p99)
  - Tokens used (when available)
  - Rate limit hits
  - Circuit breaker trips

Data is stored in-memory and exposed via /api/v1/metrics endpoint.
Reset on application restart — this is intentional for a dev system.
"""

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

from loguru import logger


# Approximate blended price per 1M tokens (USD). These are rough public-list
# estimates for budgeting/visibility, NOT billing-accurate — tune per contract.
_PRICE_PER_1M_USD: dict[str, float] = {
    "gemini": 0.30,
    "groq": 0.20,
    "openrouter": 0.00,   # free-tier models by default
    "nvidia": 0.00,
    "bedrock": 2.00,
}


def estimate_cost_usd(provider: str, tokens: int) -> float:
    """Rough cost estimate for a provider given total tokens used."""
    return (tokens / 1_000_000) * _PRICE_PER_1M_USD.get(provider, 0.0)


@dataclass
class LatencyWindow:
    """Sliding window of latency samples for percentile calculation."""
    samples: deque = field(default_factory=lambda: deque(maxlen=500))

    def add(self, latency_ms: float) -> None:
        self.samples.append(latency_ms)

    @property
    def p50(self) -> float:
        return self._percentile(50)

    @property
    def p95(self) -> float:
        return self._percentile(95)

    @property
    def p99(self) -> float:
        return self._percentile(99)

    @property
    def avg(self) -> float:
        if not self.samples:
            return 0.0
        return sum(self.samples) / len(self.samples)

    def _percentile(self, pct: int) -> float:
        if not self.samples:
            return 0.0
        sorted_samples = sorted(self.samples)
        idx = int(len(sorted_samples) * pct / 100)
        idx = min(idx, len(sorted_samples) - 1)
        return sorted_samples[idx]

    def to_dict(self) -> dict:
        return {
            "count": len(self.samples),
            "avg_ms": round(self.avg, 1),
            "p50_ms": round(self.p50, 1),
            "p95_ms": round(self.p95, 1),
            "p99_ms": round(self.p99, 1),
        }


@dataclass
class ProviderMetrics:
    """Metrics for a single LLM provider."""
    provider_name: str
    total_requests: int = 0
    successful_requests: int = 0
    failed_requests: int = 0
    rate_limit_hits: int = 0
    circuit_breaker_trips: int = 0
    total_tokens_used: int = 0
    latency: LatencyWindow = field(default_factory=LatencyWindow)
    _started_at: float = field(default_factory=time.time)

    @property
    def success_rate(self) -> float:
        if self.total_requests == 0:
            return 1.0
        return self.successful_requests / self.total_requests

    @property
    def error_rate(self) -> float:
        return 1.0 - self.success_rate

    @property
    def uptime_seconds(self) -> float:
        return time.time() - self._started_at

    def to_dict(self) -> dict:
        return {
            "provider": self.provider_name,
            "total_requests": self.total_requests,
            "successful_requests": self.successful_requests,
            "failed_requests": self.failed_requests,
            "rate_limit_hits": self.rate_limit_hits,
            "success_rate": round(self.success_rate * 100, 1),
            "error_rate": round(self.error_rate * 100, 1),
            "circuit_breaker_trips": self.circuit_breaker_trips,
            "total_tokens_used": self.total_tokens_used,
            "estimated_cost_usd": round(estimate_cost_usd(self.provider_name, self.total_tokens_used), 4),
            "latency": self.latency.to_dict(),
            "uptime_seconds": round(self.uptime_seconds, 0),
        }


class MetricsCollector:
    """
    Singleton metrics collector for all LLM providers.
    Thread-safe via in-memory data structures (no locks needed for reads).
    """

    _instance: Optional["MetricsCollector"] = None

    def __new__(cls) -> "MetricsCollector":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        self._providers: dict[str, ProviderMetrics] = {}
        self._global_start = time.time()
        logger.info("📊 Metrics collector initialized")

    def _ensure_provider(self, provider: str) -> ProviderMetrics:
        """Get or create metrics for a provider."""
        if provider not in self._providers:
            self._providers[provider] = ProviderMetrics(provider_name=provider)
        return self._providers[provider]

    def record_request(self, provider: str) -> None:
        """Record a new request to a provider."""
        m = self._ensure_provider(provider)
        m.total_requests += 1

    def record_success(self, provider: str, latency_ms: float, tokens: int = 0) -> None:
        """Record a successful response."""
        m = self._ensure_provider(provider)
        m.successful_requests += 1
        m.latency.add(latency_ms)
        m.total_tokens_used += tokens

    def record_failure(self, provider: str) -> None:
        """Record a failed request."""
        m = self._ensure_provider(provider)
        m.failed_requests += 1

    def record_rate_limit(self, provider: str) -> None:
        """Record a rate limit hit."""
        m = self._ensure_provider(provider)
        m.rate_limit_hits += 1

    def record_circuit_trip(self, provider: str) -> None:
        """Record a circuit breaker trip."""
        m = self._ensure_provider(provider)
        m.circuit_breaker_trips += 1

    def get_metrics(self) -> dict:
        """Get all metrics as a dictionary."""
        providers = {
            name: m.to_dict() for name, m in self._providers.items()
        }

        # Aggregate totals
        total_requests = sum(m.total_requests for m in self._providers.values())
        total_success = sum(m.successful_requests for m in self._providers.values())
        total_failures = sum(m.failed_requests for m in self._providers.values())
        total_rate_limits = sum(m.rate_limit_hits for m in self._providers.values())
        total_tokens = sum(m.total_tokens_used for m in self._providers.values())
        total_cost = sum(
            estimate_cost_usd(name, m.total_tokens_used)
            for name, m in self._providers.items()
        )

        return {
            "uptime_seconds": round(time.time() - self._global_start, 0),
            "total_requests": total_requests,
            "total_successful": total_success,
            "total_failed": total_failures,
            "total_rate_limits": total_rate_limits,
            "total_tokens_used": total_tokens,
            "total_estimated_cost_usd": round(total_cost, 4),
            "global_success_rate": round(
                (total_success / total_requests * 100) if total_requests > 0 else 100, 1
            ),
            "providers": providers,
        }

    @classmethod
    def get_instance(cls) -> "MetricsCollector":
        return cls()

    @classmethod
    def reset(cls) -> None:
        cls._instance = None
