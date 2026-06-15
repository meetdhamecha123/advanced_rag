"""Unit tests for the RouterAgent fast (keyword) classification path."""

import pytest

from app.agents.router_agent import RouterAgent
from app.agents.agent_context import AgentContext


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query,expected_type,expected_strategy",
    [
        ("Compare A and B", "analytical", "hybrid"),
        ("summarize this document", "summary", "hybrid"),
        ("what is the relationship between X and Y", "multi_hop", "hybrid"),
    ],
)
async def test_keyword_routing(query, expected_type, expected_strategy):
    agent = RouterAgent()
    ctx = AgentContext(query=query)
    await agent.execute(ctx)
    assert ctx.query_type == expected_type
    assert ctx.search_strategy == expected_strategy
