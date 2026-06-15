"""
Confirmation Gate — human-in-the-loop safety for destructive MCP actions.

A workflow that hits a write/destructive step parks a PendingConfirmation here
and awaits the user's decision (confirm/reject) via the API, or times out.

Two backends, chosen automatically:
  - Redis (when REDIS_URL is set) — pending items and decisions live in Redis,
    so confirmations work across uvicorn workers: the worker running the
    workflow polls Redis for a decision that any worker may have written.
  - In-memory (default) — single-process asyncio.Event, zero infrastructure.

All methods are async (Redis I/O); the in-memory path is still effectively
instant. See fixes #4/#12.
"""

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Optional

from loguru import logger

from app.core.redis_state import get_redis


_PENDING_HASH = "mcp:pending:{id}"
_PENDING_SET = "mcp:pending:ids"
_DECISION_KEY = "mcp:decision:{id}"
_TTL_SECONDS = 900  # pending/decision keys self-expire after 15 min


@dataclass
class PendingConfirmation:
    execution_id: str
    provider: str
    action: str
    params: dict
    description: str
    safety_level: str
    created_at: float = field(default_factory=time.time)
    is_pending: bool = True
    confirmed: Optional[bool] = None
    _event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)

    def to_dict(self) -> dict:
        return {
            "execution_id": self.execution_id,
            "provider": self.provider,
            "action": self.action,
            "params": self.params,
            "description": self.description,
            "safety_level": self.safety_level,
            "created_at": self.created_at,
            "is_pending": self.is_pending,
            "confirmed": self.confirmed,
        }


class ConfirmationGate:
    def __init__(self, default_timeout: int = 300):
        self._pending: dict[str, PendingConfirmation] = {}
        self._default_timeout = default_timeout
        self._redis = get_redis()

    async def create_pending(
        self, execution_id, provider, action, params, description, safety_level
    ) -> PendingConfirmation:
        pending = PendingConfirmation(
            execution_id=execution_id, provider=provider, action=action,
            params=params, description=description, safety_level=safety_level,
        )
        self._pending[execution_id] = pending
        if self._redis:
            try:
                await self._redis.hset(_PENDING_HASH.format(id=execution_id), mapping={
                    "provider": provider, "action": action,
                    "params": json.dumps(params), "description": description,
                    "safety_level": safety_level, "created_at": str(pending.created_at),
                })
                await self._redis.expire(_PENDING_HASH.format(id=execution_id), _TTL_SECONDS)
                await self._redis.sadd(_PENDING_SET, execution_id)
            except Exception as e:
                logger.debug(f"Redis create_pending skipped: {e}")
        logger.info(f"⏸️ Pending confirmation: {execution_id} ({provider}/{action})")
        return pending

    async def confirm(self, execution_id) -> bool:
        return await self._resolve(execution_id, True)

    async def reject(self, execution_id) -> bool:
        return await self._resolve(execution_id, False)

    async def _resolve(self, execution_id, decision: bool) -> bool:
        existed = False
        p = self._pending.get(execution_id)
        if p and p.is_pending:
            p.confirmed = decision
            p.is_pending = False
            p._event.set()
            existed = True
        if self._redis:
            try:
                await self._redis.set(
                    _DECISION_KEY.format(id=execution_id), "1" if decision else "0", ex=_TTL_SECONDS
                )
                await self._redis.srem(_PENDING_SET, execution_id)
                await self._redis.delete(_PENDING_HASH.format(id=execution_id))
                existed = True  # decision recorded for whichever worker is waiting
            except Exception as e:
                logger.debug(f"Redis resolve skipped: {e}")
        return existed

    async def wait_for_decision(self, execution_id, timeout=None) -> bool:
        timeout = timeout or self._default_timeout

        if self._redis:
            deadline = time.time() + timeout
            key = _DECISION_KEY.format(id=execution_id)
            while time.time() < deadline:
                try:
                    val = await self._redis.get(key)
                    if val is not None:
                        return val == "1"
                except Exception as e:
                    logger.debug(f"Redis poll error: {e}")
                await asyncio.sleep(1.0)
            p = self._pending.get(execution_id)
            if p:
                p.is_pending = False
                p.confirmed = False
            return False

        # In-memory fallback
        p = self._pending.get(execution_id)
        if not p:
            return False
        try:
            await asyncio.wait_for(p._event.wait(), timeout)
            return p.confirmed or False
        except asyncio.TimeoutError:
            p.is_pending = False
            p.confirmed = False
            return False

    async def get_pending(self, execution_id) -> Optional[PendingConfirmation]:
        return self._pending.get(execution_id)

    async def get_all_pending(self) -> list[PendingConfirmation]:
        if self._redis:
            try:
                ids = await self._redis.smembers(_PENDING_SET)
                out: list[PendingConfirmation] = []
                for eid in ids:
                    h = await self._redis.hgetall(_PENDING_HASH.format(id=eid))
                    if not h:
                        await self._redis.srem(_PENDING_SET, eid)
                        continue
                    out.append(PendingConfirmation(
                        execution_id=eid, provider=h.get("provider", ""),
                        action=h.get("action", ""), params=json.loads(h.get("params", "{}")),
                        description=h.get("description", ""), safety_level=h.get("safety_level", ""),
                        created_at=float(h.get("created_at", 0) or 0),
                    ))
                return out
            except Exception as e:
                logger.debug(f"Redis get_all_pending fell back to memory: {e}")
        return [p for p in self._pending.values() if p.is_pending]

    async def cleanup_expired(self, max_age: int = 600) -> None:
        # Redis keys self-expire via TTL; just prune the local mirror.
        now = time.time()
        expired = [eid for eid, p in self._pending.items() if now - p.created_at > max_age]
        for eid in expired:
            del self._pending[eid]


_gate_instance: Optional[ConfirmationGate] = None


def get_confirmation_gate() -> ConfirmationGate:
    """Return the process-local ConfirmationGate singleton."""
    global _gate_instance
    if _gate_instance is None:
        _gate_instance = ConfirmationGate()
    return _gate_instance
