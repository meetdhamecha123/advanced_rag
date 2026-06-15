"""Unit tests for cost/token budgeting in the metrics collector."""

from app.llm.metrics import estimate_cost_usd, MetricsCollector


def test_estimate_cost_known_and_unknown():
    assert estimate_cost_usd("gemini", 1_000_000) == 0.30
    assert estimate_cost_usd("groq", 500_000) == 0.10
    assert estimate_cost_usd("unknown-provider", 1_000_000) == 0.0


def test_collector_aggregates_tokens_and_cost():
    MetricsCollector.reset()
    mc = MetricsCollector.get_instance()
    mc.record_request("gemini")
    mc.record_success("gemini", 120.0, tokens=1_000_000)

    data = mc.get_metrics()
    assert data["total_tokens_used"] == 1_000_000
    assert data["total_estimated_cost_usd"] == 0.30
    assert data["providers"]["gemini"]["estimated_cost_usd"] == 0.30
    MetricsCollector.reset()
