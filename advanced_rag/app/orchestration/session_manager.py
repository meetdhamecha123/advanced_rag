"""
Session Manager — tracks orchestration session lifecycle per query.

Phase 3 (Step 7).

Every query gets a short session_id that:
  - Ties together all thinking steps, tasks, and timing for that query
  - Produces a structured audit log on completion or failure
  - Explicitly releases memory on close (no lingering session state)

The SessionManager is a lightweight in-process store (no DB required).
Sessions are short-lived: created at query start, closed at query end.

Usage (in QueryService):
    session_mgr = SessionManager.get_instance()
    session = session_mgr.create(query)
    try:
        result = await pipeline.run(...)
    except Exception as e:
        session.fail(str(e))
        raise
    finally:
        session_mgr.close(session.session_id)
"""

import time
import uuid
from dataclasses import dataclass, field
from typing import Optional

from loguru import logger


# ── OrchestrationSession ──────────────────────────────────────────────────────

@dataclass
class OrchestrationSession:
    """
    Tracks the full lifecycle of a single query execution.

    Attributes:
        session_id:    Short 8-char unique ID (e.g. "a3f9b2c1").
        query:         The original user query (truncated to 200 chars for logs).
        started_at:    Unix timestamp when the session was created.
        ended_at:      Unix timestamp when the session was closed (0 = still active).
        status:        "active" | "completed" | "failed"
        task_count:    How many ParsedTasks were executed (0 = linear pipeline).
        is_dag:        True if the DAG executor ran (multi-task query).
        error:         Error message if status == "failed".
        thinking_steps: Snapshot of thinking steps at session close (for audit).
    """
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    query: str = ""
    started_at: float = field(default_factory=time.time)
    ended_at: float = 0.0
    status: str = "active"       # "active" | "completed" | "failed"
    task_count: int = 0          # 0 = linear pipeline, N = DAG tasks
    is_dag: bool = False
    error: str = ""
    thinking_steps: list = field(default_factory=list)

    @property
    def elapsed_ms(self) -> float:
        """Elapsed time in ms. Uses now if session is still active."""
        end = self.ended_at if self.ended_at else time.time()
        return (end - self.started_at) * 1000

    def complete(self) -> None:
        """Mark the session as successfully completed."""
        self.ended_at = time.time()
        self.status = "completed"

    def fail(self, error: str) -> None:
        """Mark the session as failed with an error message."""
        self.ended_at = time.time()
        self.status = "failed"
        self.error = error

    def __repr__(self) -> str:
        return (
            f"OrchestrationSession(id={self.session_id!r}, "
            f"status={self.status!r}, elapsed={self.elapsed_ms:.0f}ms)"
        )


# ── SessionManager ────────────────────────────────────────────────────────────

class SessionManager:
    """
    In-process session lifecycle manager.

    Singleton pattern: use SessionManager.get_instance() to get the
    shared instance across the application.

    Thread-safe for read access. Session creation/closure are called
    from within a single async task per query (no concurrent writes
    to the same session).
    """

    _instance: Optional["SessionManager"] = None
    _sessions: dict[str, OrchestrationSession] = {}

    # ── Singleton ─────────────────────────────────────────────────────────

    @classmethod
    def get_instance(cls) -> "SessionManager":
        """Get the shared SessionManager instance."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    # ── Session lifecycle ─────────────────────────────────────────────────

    def create(self, query: str) -> OrchestrationSession:
        """
        Create and register a new session for the given query.

        Args:
            query: The user's query string.

        Returns:
            A new OrchestrationSession (status="active").
        """
        session = OrchestrationSession(query=query[:200])
        self._sessions[session.session_id] = session

        logger.info(
            f"📋 Session {session.session_id} | START | "
            f"query={query[:60]!r}"
        )
        return session

    def close(self, session_id: str) -> Optional[OrchestrationSession]:
        """
        Close and remove a session, emitting an audit log entry.

        Args:
            session_id: The session to close.

        Returns:
            The closed session (for inspection), or None if not found.
        """
        session = self._sessions.pop(session_id, None)
        if not session:
            logger.debug(f"SessionManager: session {session_id!r} not found (already closed?)")
            return None

        # Mark complete if still active (no explicit fail() called)
        if session.status == "active":
            session.complete()

        self._log_audit(session)
        return session

    def get(self, session_id: str) -> Optional[OrchestrationSession]:
        """Get a session by ID without closing it."""
        return self._sessions.get(session_id)

    def list_active(self) -> list[OrchestrationSession]:
        """Return all currently active sessions (useful for monitoring)."""
        return list(self._sessions.values())

    # ── Audit log ─────────────────────────────────────────────────────────

    def _log_audit(self, session: OrchestrationSession) -> None:
        """
        Emit a structured audit log entry when a session closes.

        This produces a single log line per query with full timing,
        status, and task metadata — much easier to grep than scattered
        loguru prints throughout the pipeline.
        """
        pipeline_type = "DAG" if session.is_dag else "linear"
        task_info = f"tasks={session.task_count}" if session.is_dag else "linear-pipeline"

        if session.status == "completed":
            logger.info(
                f"📋 Session {session.session_id} | DONE  | "
                f"{session.elapsed_ms:.0f}ms | {pipeline_type} | "
                f"{task_info} | query={session.query[:60]!r}"
            )
        elif session.status == "failed":
            logger.warning(
                f"📋 Session {session.session_id} | FAIL  | "
                f"{session.elapsed_ms:.0f}ms | {pipeline_type} | "
                f"{task_info} | error={session.error[:80]!r} | "
                f"query={session.query[:60]!r}"
            )

    # ── Stats ─────────────────────────────────────────────────────────────

    def stats(self) -> dict:
        """Return current session statistics (for health endpoints)."""
        active = self._sessions.values()
        return {
            "active_sessions": len(active),
            "session_ids": [s.session_id for s in active],
        }
