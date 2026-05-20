"""
DB Tool — wraps DBAgent as a standard tool callable by the ToolRegistry.

The DBAgent is a full NL-to-SQL pipeline (Analyze → Generate → Validate →
Execute → Format). This thin wrapper gives it the same interface pattern
as RetrievalTool and CacheTool so the ToolRegistry can instantiate and
call it uniformly.

The DBTool is stateless — ConnectionManager is resolved lazily from
the application's dependency injection on each call.
"""

from typing import Optional, Any

from loguru import logger


class DBTool:
    """
    Thin wrapper around DBAgent that exposes a standard `query()` method.

    The ToolRegistry resolves this class via tool_manifest.json when
    action="QUERY_DATABASE" and service="database".

    The underlying DBAgent handles:
      1. AnalyzeSchema  — load table definitions from the connection
      2. GenerateSQL    — LLM converts natural language → SQL
      3. ValidateSQL    — safety sanitization (read-only enforcement)
      4. ExecuteSQL     — run via DuckDB federation
      5. FormatResults  — LLM summarizes results in natural language
    """

    def __init__(self):
        # ConnectionManager is resolved lazily so this class can be
        # safely instantiated by the ToolRegistry without triggering
        # any I/O or file-system access.
        self._conn_manager: Optional[Any] = None

    # ── Public API ────────────────────────────────────────────────────────

    async def query(
        self,
        question: str,
        connection_ids: Optional[list[str]] = None,
        stream: bool = False,
        **kwargs,
    ) -> Any:
        """
        Execute a natural language question against connected databases.

        Args:
            question:       Natural language question (e.g. "Show all sales from last month").
            connection_ids: List of connection IDs to query. If None, uses all active connections.
            stream:         If True, returns an async generator of SSE events.
                            If False (default), returns a DBAgentState with .answer and .results.
            **kwargs:       Passed through to DBAgent.run() (e.g. max_retries).

        Returns:
            DBAgentState object with:
              - .answer       (str)  Natural language answer
              - .results      (dict) Raw columns + rows
              - .generated_sql (str) The SQL that was run
              - .thinking_steps (list) Audit trail for the UI
              - .error        (str | None) Error message if failed

        Raises:
            RuntimeError: If no database connections are available.
        """
        conn_manager = self._get_conn_manager()
        conn_ids = await self._resolve_connection_ids(conn_manager, connection_ids)

        if not conn_ids:
            raise RuntimeError(
                "DBTool: no database connections available. "
                "Please add a connection in the Database tab first."
            )

        from app.database_comm.db_agent import DBAgent
        agent = DBAgent(conn_manager)

        if stream:
            return agent.run_stream(question=question, connection_ids=conn_ids)
        else:
            state = await agent.run(question=question, connection_ids=conn_ids)
            logger.info(
                f"DBTool: question={question[:60]!r} → "
                f"sql={state.generated_sql[:80]!r} "
                f"rows={state.results['row_count'] if state.results else 0} "
                f"error={state.error!r}"
            )
            return state

    async def query_stream(
        self,
        question: str,
        connection_ids: Optional[list[str]] = None,
    ):
        """
        Streaming variant — yields SSE event dicts as the agent works.

        Event types (same as DBAgent.run_stream):
          {"type": "thinking", "data": {...}}   — step updates for the UI
          {"type": "sql",      "data": "..."}   — generated SQL
          {"type": "results",  "data": {...}}   — query results (columns + rows)
          {"type": "text",     "data": "..."}   — answer text chunks
          {"type": "done",     "data": {...}}   — completion metadata
          {"type": "error",    "data": "..."}   — error message
        """
        conn_manager = self._get_conn_manager()
        conn_ids = await self._resolve_connection_ids(conn_manager, connection_ids)

        if not conn_ids:
            yield {"type": "error", "data": "No database connections available."}
            return

        from app.database_comm.db_agent import DBAgent
        agent = DBAgent(conn_manager)
        async for event in agent.run_stream(question=question, connection_ids=conn_ids):
            yield event

    # ── Private ───────────────────────────────────────────────────────────

    def _get_conn_manager(self):
        """
        Lazily resolve the ConnectionManager from app DI.

        The ConnectionManager is a singleton managed by the FastAPI app.
        We import it here (not at module load) to avoid circular imports
        and to keep the ToolRegistry instantiation lightweight.
        """
        if self._conn_manager is None:
            try:
                from app.api.v1.endpoints.database import get_connection_manager
                self._conn_manager = get_connection_manager()
            except ImportError:
                # Fallback: create a local ConnectionManager with default storage
                from pathlib import Path
                from app.database_comm.connection_manager import ConnectionManager
                storage = Path("storage/db_connections")
                self._conn_manager = ConnectionManager(storage_dir=str(storage))
                logger.debug("DBTool: using standalone ConnectionManager (no DI)")
        return self._conn_manager

    @staticmethod
    async def _resolve_connection_ids(
        conn_manager,
        requested: Optional[list[str]],
    ) -> list[str]:
        """
        Resolve connection IDs.

        If `requested` is provided, use it as-is.
        Otherwise fall back to all active connections in the manager.
        """
        if requested:
            return requested

        # Fall back to all available connections
        try:
            all_conns = conn_manager.list_connections()
            ids = [c.id for c in all_conns]
            if ids:
                logger.debug(f"DBTool: no connection_ids specified — using all {len(ids)} connections")
            return ids
        except Exception as e:
            logger.warning(f"DBTool: could not list connections: {e}")
            return []
