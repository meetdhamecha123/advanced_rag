"""
Prometheus exporter.

Exposes three families of signals at GET /metrics (Prometheus text format):

  1. HTTP        — request count + latency histogram, recorded by
                   PrometheusMiddleware (labelled by method, route template,
                   status — route template, not raw path, to bound cardinality).
  2. LLM/gateway — bridged live from the existing in-memory MetricsCollector and
                   LLMGateway key-pool health via a custom collector, so the
                   Monitoring page can reflect real provider health/throughput.
  3. Process     — CPU, memory, GC, python_info (prometheus_client default
                   collectors, registered automatically on import).

NOTE: like the rest of the in-memory metrics, these are per-process. Under
multiple workers, scrape each worker (or move to a Redis/pushgateway model)
once shared state lands (fixes #4/#11/#12).

Distributed tracing (OpenTelemetry spans across the RAG pipeline) is the
remaining half of observability and is intentionally out of scope here.
"""

import time
from typing import Callable

from fastapi import Request, Response
from loguru import logger
from starlette.middleware.base import BaseHTTPMiddleware

from prometheus_client import (
    Counter,
    Histogram,
    generate_latest,
    CONTENT_TYPE_LATEST,
    REGISTRY,
)
from prometheus_client.core import GaugeMetricFamily, CounterMetricFamily


# ── HTTP metrics (incremented by the middleware) ─────────────────────────────
HTTP_REQUESTS = Counter(
    "rag_http_requests_total",
    "Total HTTP requests.",
    ["method", "path", "status"],
)
HTTP_LATENCY = Histogram(
    "rag_http_request_duration_seconds",
    "HTTP request latency in seconds.",
    ["method", "path"],
)


def _route_template(request: Request) -> str:
    """Use the matched route template (e.g. /documents/{id}) to bound cardinality."""
    route = request.scope.get("route")
    return getattr(route, "path", request.url.path)


class PrometheusMiddleware(BaseHTTPMiddleware):
    """Record per-request count and latency for the Prometheus exporter."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        start = time.perf_counter()
        response = await call_next(request)
        duration = time.perf_counter() - start

        # Don't let the scrape endpoint measure itself.
        if request.url.path != "/metrics":
            path = _route_template(request)
            HTTP_LATENCY.labels(request.method, path).observe(duration)
            HTTP_REQUESTS.labels(request.method, path, str(response.status_code)).inc()
        return response


class LLMMetricsCollector:
    """Bridges the in-memory MetricsCollector + gateway health into Prometheus on scrape."""

    def collect(self):
        # ── Per-provider LLM metrics ──────────────────────────────────────
        try:
            from app.llm.metrics import MetricsCollector

            data = MetricsCollector.get_instance().get_metrics()
            providers = data.get("providers", {})

            req = CounterMetricFamily(
                "rag_llm_requests_total", "LLM requests by provider.", labels=["provider"]
            )
            success = CounterMetricFamily(
                "rag_llm_success_total", "Successful LLM responses.", labels=["provider"]
            )
            failed = CounterMetricFamily(
                "rag_llm_failures_total", "Failed LLM requests.", labels=["provider"]
            )
            ratelimit = CounterMetricFamily(
                "rag_llm_rate_limit_hits_total", "LLM rate-limit hits.", labels=["provider"]
            )
            latency = GaugeMetricFamily(
                "rag_llm_latency_ms", "LLM latency by quantile.", labels=["provider", "quantile"]
            )
            tokens = CounterMetricFamily(
                "rag_llm_tokens_total", "Tokens used by provider.", labels=["provider"]
            )
            cost = GaugeMetricFamily(
                "rag_llm_estimated_cost_usd", "Estimated spend by provider (USD).", labels=["provider"]
            )

            for name, m in providers.items():
                req.add_metric([name], m.get("total_requests", 0))
                success.add_metric([name], m.get("successful_requests", 0))
                failed.add_metric([name], m.get("failed_requests", 0))
                ratelimit.add_metric([name], m.get("rate_limit_hits", 0))
                tokens.add_metric([name], m.get("total_tokens_used", 0))
                cost.add_metric([name], m.get("estimated_cost_usd", 0.0))
                lat = m.get("latency", {})
                latency.add_metric([name, "p50"], lat.get("p50_ms", 0.0))
                latency.add_metric([name, "p95"], lat.get("p95_ms", 0.0))
                latency.add_metric([name, "p99"], lat.get("p99_ms", 0.0))

            yield req
            yield success
            yield failed
            yield ratelimit
            yield tokens
            yield cost
            yield latency
        except Exception as e:  # never break a scrape
            logger.debug(f"LLM metrics collect skipped: {e}")

        # ── Gateway key-pool health ───────────────────────────────────────
        try:
            from app.llm.gateway import LLMGateway

            gateway = LLMGateway.get_instance()
            keys = GaugeMetricFamily(
                "rag_llm_keys", "LLM API keys by state.", labels=["state"]
            )
            keys.add_metric(["available"], gateway._key_pool.available_keys)
            keys.add_metric(["total"], gateway._key_pool.total_keys)
            yield keys
        except Exception as e:
            logger.debug(f"Gateway metrics collect skipped: {e}")


_registered = False


def setup_prometheus() -> None:
    """Register the custom collector once (idempotent)."""
    global _registered
    if _registered:
        return
    try:
        REGISTRY.register(LLMMetricsCollector())
        _registered = True
        logger.info("📈 Prometheus exporter registered (GET /metrics)")
    except Exception as e:
        logger.warning(f"Prometheus collector registration failed: {e}")


def render_latest() -> tuple[bytes, str]:
    """Return (payload, content_type) for the /metrics endpoint."""
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
