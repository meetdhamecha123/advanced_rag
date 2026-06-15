"""Unit tests for the MCP confirmation gate (in-memory mode, no REDIS_URL)."""

import asyncio

import pytest

from app.integrations.mcp.confirmation_gate import ConfirmationGate


@pytest.mark.asyncio
async def test_create_and_confirm():
    gate = ConfirmationGate()
    p = await gate.create_pending("e1", "gmail", "send_email", {"to": "a@b.com"}, "desc", "write_destructive")
    assert p.is_pending is True

    assert await gate.confirm("e1") is True
    assert p.confirmed is True
    assert p.is_pending is False
    # Confirming an already-resolved item is a no-op.
    assert await gate.confirm("e1") is False


@pytest.mark.asyncio
async def test_reject():
    gate = ConfirmationGate()
    await gate.create_pending("e2", "slack", "send_message", {}, "d", "write")
    assert await gate.reject("e2") is True
    p = await gate.get_pending("e2")
    assert p.confirmed is False


@pytest.mark.asyncio
async def test_get_all_pending_excludes_resolved():
    gate = ConfirmationGate()
    await gate.create_pending("a", "gmail", "x", {}, "d", "write")
    await gate.create_pending("b", "gmail", "y", {}, "d", "write")
    await gate.confirm("a")
    ids = {p.execution_id for p in await gate.get_all_pending()}
    assert ids == {"b"}


@pytest.mark.asyncio
async def test_wait_for_decision_confirm():
    gate = ConfirmationGate()
    await gate.create_pending("w", "gmail", "x", {}, "d", "write")

    async def confirmer():
        await asyncio.sleep(0.01)
        await gate.confirm("w")

    task = asyncio.create_task(confirmer())
    result = await gate.wait_for_decision("w", timeout=2)
    await task
    assert result is True


@pytest.mark.asyncio
async def test_wait_for_decision_timeout():
    gate = ConfirmationGate()
    await gate.create_pending("t", "gmail", "x", {}, "d", "write")
    result = await gate.wait_for_decision("t", timeout=0.05)
    assert result is False
