"""
RAG State — TypedDict for LangGraph StateGraph.

Wraps the existing AgentContext (which accumulates all data during the pipeline)
plus extra fields for LangGraph-specific tracking.
"""

from typing import Optional
from typing_extensions import TypedDict

from app.agents.agent_context import AgentContext


class RAGState(TypedDict):
    """
    State object that flows through the LangGraph RAG pipeline.

    The AgentContext inside does all the heavy lifting (storing chunks,
    answer, thinking steps, etc). The RAGState adds LangGraph-level
    metadata around it.
    """
    # Core — the existing context that all agents read/write
    context: AgentContext

    # Input parameters (copied into context, but kept here for graph clarity)
    query: str
    document_ids: Optional[list[str]]
    top_k: int
    history_context: Optional[str]

    # LangGraph tracking
    current_node: str          # Which node is executing now
    error: Optional[str]       # Error message if any node fails
    from_cache: bool           # Whether result came from cache fallback
    synthesis_attempts: int    # Track re-synthesis count for conditional routing
