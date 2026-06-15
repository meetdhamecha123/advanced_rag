"""
OpenTelemetry tracing.

Design goals:
  - Zero-config no-op by default. Spans are always safe to create; when tracing
    is disabled (or OTel isn't installed) get_tracer() returns a no-op tracer.
  - Opt-in via settings.otel_enabled. When enabled, a TracerProvider with an
    OTLP exporter is installed and the FastAPI app + HTTPX client are
    auto-instrumented, giving per-request and outbound-call spans for free.
  - Endpoint is taken from the standard OTEL_EXPORTER_OTLP_ENDPOINT env var
    (default http://localhost:4317), so it plugs into any OTel collector
    (Jaeger, Tempo, Honeycomb, etc.) without code changes.

Usage in pipeline code:
    from app.observability.tracing import get_tracer
    tracer = get_tracer()
    with tracer.start_as_current_span("rag.retrieve") as span:
        span.set_attribute("top_k", top_k)
        ...
"""

from contextlib import contextmanager
from typing import Iterator

from loguru import logger

try:
    from opentelemetry import trace as _trace
    _OTEL_AVAILABLE = True
except Exception:  # opentelemetry not installed
    _trace = None
    _OTEL_AVAILABLE = False


class _NoopSpan:
    def set_attribute(self, *_args, **_kwargs) -> None:
        pass

    def record_exception(self, *_args, **_kwargs) -> None:
        pass

    def set_status(self, *_args, **_kwargs) -> None:
        pass


class _NoopTracer:
    @contextmanager
    def start_as_current_span(self, _name: str, *_args, **_kwargs) -> Iterator[_NoopSpan]:
        yield _NoopSpan()


_NOOP_TRACER = _NoopTracer()


def get_tracer(name: str = "advanced-rag"):
    """Return a tracer. Real spans when configured, otherwise a safe no-op."""
    if _OTEL_AVAILABLE:
        return _trace.get_tracer(name)
    return _NOOP_TRACER


def setup_tracing(app) -> None:
    """Install the OTel provider + exporter and instrument FastAPI. Idempotent-ish."""
    from app.config.settings import get_settings

    settings = get_settings()
    if not getattr(settings, "otel_enabled", False):
        logger.info("🔭 OTel tracing disabled (set OTEL_ENABLED=true to enable)")
        return

    if not _OTEL_AVAILABLE:
        logger.warning("🔭 OTEL_ENABLED=true but opentelemetry SDK is not installed")
        return

    try:
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        resource = Resource.create(
            {"service.name": getattr(settings, "otel_service_name", "advanced-rag")}
        )
        provider = TracerProvider(resource=resource)
        # OTLPSpanExporter reads OTEL_EXPORTER_OTLP_ENDPOINT from the environment.
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        _trace.set_tracer_provider(provider)

        FastAPIInstrumentor.instrument_app(app)

        # Best-effort: trace outbound HTTPX calls (LLM/provider requests).
        try:
            from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

            HTTPXClientInstrumentor().instrument()
        except Exception:
            pass

        logger.info("🔭 OTel tracing enabled → exporting spans via OTLP")
    except Exception as e:
        logger.warning(f"🔭 OTel setup failed (continuing without tracing): {e}")
