"""
Conversation Memory — per-session short-term memory for the DB agent.

Lets follow-up questions ("now only the 2024 ones", "delete those") resolve
against earlier turns. In-process and TTL-bounded; correct for a single-worker
deployment. For multi-worker, back this with Redis (same interface).
"""

import time
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Turn:
    """One question/answer exchange in a session."""
    question: str
    sql: str = ""
    answer: str = ""
    result_summary: str = ""        # e.g. "12 rows; columns: id, name, total"
    intent: str = "READ"
    ts: float = field(default_factory=time.time)


class ConversationMemory:
    """Bounded per-session history of recent turns."""

    def __init__(self, max_turns: int = 8, ttl_seconds: float = 3600.0):
        self._sessions: dict[str, list[Turn]] = {}
        self._max_turns = max_turns
        self._ttl = ttl_seconds

    def _prune(self) -> None:
        cutoff = time.time() - self._ttl
        for sid in list(self._sessions.keys()):
            turns = [t for t in self._sessions[sid] if t.ts >= cutoff]
            if turns:
                self._sessions[sid] = turns
            else:
                del self._sessions[sid]

    def add(self, session_id: Optional[str], turn: Turn) -> None:
        if not session_id:
            return
        self._prune()
        turns = self._sessions.setdefault(session_id, [])
        turns.append(turn)
        if len(turns) > self._max_turns:
            del turns[: len(turns) - self._max_turns]

    def get(self, session_id: Optional[str]) -> list[Turn]:
        if not session_id:
            return []
        self._prune()
        return self._sessions.get(session_id, [])

    def render(self, session_id: Optional[str], max_turns: int = 5) -> str:
        """Compact text block of recent turns for prompt context."""
        turns = self.get(session_id)[-max_turns:]
        if not turns:
            return ""
        lines = ["RECENT CONVERSATION (most recent last) — use to resolve follow-ups like 'those', 'that table', 'the previous result':"]
        for i, t in enumerate(turns, 1):
            lines.append(f"[{i}] User: {t.question}")
            if t.sql:
                lines.append(f"    SQL: {t.sql}")
            if t.result_summary:
                lines.append(f"    Result: {t.result_summary}")
            if t.answer:
                ans = t.answer.replace("\n", " ")
                lines.append(f"    Answer: {ans[:200]}")
        return "\n".join(lines)

    def clear(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)


_memory = ConversationMemory()


def get_memory() -> ConversationMemory:
    return _memory
