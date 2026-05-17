"""
LangGraph-based RAG pipeline.

Replaces the custom Orchestrator with a LangGraph StateGraph:
  Router → Retrieval → Synthesis

Same behavior, but now the pipeline is a compiled graph that can be
extended with conditional edges, retries, and new nodes in future phases.
"""
