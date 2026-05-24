"""Confirmation Gate — human-in-the-loop safety."""
import asyncio, time
from dataclasses import dataclass, field
from typing import Optional
from loguru import logger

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

    def to_dict(self):
        return {"execution_id": self.execution_id, "provider": self.provider, "action": self.action, "params": self.params, "description": self.description, "safety_level": self.safety_level, "created_at": self.created_at, "is_pending": self.is_pending, "confirmed": self.confirmed}

class ConfirmationGate:
    def __init__(self, default_timeout=300):
        self._pending = {}
        self._default_timeout = default_timeout

    def create_pending(self, execution_id, provider, action, params, description, safety_level):
        pending = PendingConfirmation(execution_id=execution_id, provider=provider, action=action, params=params, description=description, safety_level=safety_level)
        self._pending[execution_id] = pending
        logger.info(f"⏸️ Pending confirmation: {execution_id} ({provider}/{action})")
        return pending

    def confirm(self, execution_id):
        p = self._pending.get(execution_id)
        if not p or not p.is_pending: return False
        p.confirmed = True; p.is_pending = False; p._event.set()
        return True

    def reject(self, execution_id):
        p = self._pending.get(execution_id)
        if not p or not p.is_pending: return False
        p.confirmed = False; p.is_pending = False; p._event.set()
        return True

    async def wait_for_decision(self, execution_id, timeout=None):
        p = self._pending.get(execution_id)
        if not p: return False
        try:
            await asyncio.wait_for(p._event.wait(), timeout or self._default_timeout)
            return p.confirmed or False
        except asyncio.TimeoutError:
            p.is_pending = False; p.confirmed = False
            return False

    def get_pending(self, execution_id): return self._pending.get(execution_id)
    def get_all_pending(self): return [p for p in self._pending.values() if p.is_pending]
    def cleanup_expired(self, max_age=600):
        now = time.time()
        expired = [eid for eid, p in self._pending.items() if now - p.created_at > max_age]
        for eid in expired: del self._pending[eid]

_gate_instance = None
def get_confirmation_gate():
    global _gate_instance
    if _gate_instance is None: _gate_instance = ConfirmationGate()
    return _gate_instance
