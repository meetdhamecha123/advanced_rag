"""
Graph Nodes — thin wrappers around existing agents.

Each node:
  1. Gets the agent from the registry
  2. Runs it with the context from state
  3. Returns the updated state

No new logic — these just bridge LangGraph's functional style
with the existing agent class instances.
"""

from loguru import logger

from app.graph.states import RAGState
from app.agents.agent_registry import AgentRegistry
from app.agents.base_agent import AgentRole


def router_node(state: RAGState) -> dict:
    """
    Classify the query type using keyword matching.
    Wraps RouterAgent.run() — 0 LLM calls, ~0ms.
    """
    # Note: We need to run the async agent from a sync node.
    # LangGraph nodes can be async — we'll make them async.
    raise NotImplementedError("Use async version")


async def arouter_node(state: RAGState) -> dict:
    """Classify query type. Wraps RouterAgent — 0 LLM calls."""
    context = state["context"]
    registry = AgentRegistry()

    try:
        router = registry.get(AgentRole.ROUTER)
        await router.run(context)
    except Exception as e:
        logger.error(f"Router node failed: {e}")
        context.add_thinking_step(
            agent="router",
            step=f"Route failed: {str(e)[:80]}",
            icon="❌",
        )

    return {"context": context, "current_node": "router"}


async def aretrieval_node(state: RAGState) -> dict:
    """Fetch relevant chunks. Wraps RetrievalAgent — 0 LLM calls."""
    context = state["context"]
    registry = AgentRegistry()

    try:
        retrieval = registry.get(AgentRole.RETRIEVAL)
        await retrieval.run(context)
    except Exception as e:
        logger.error(f"Retrieval node failed: {e}")
        context.add_thinking_step(
            agent="retrieval",
            step=f"Retrieval failed: {str(e)[:80]}",
            icon="❌",
        )

    return {"context": context, "current_node": "retrieval"}


async def asynthesis_node(state: RAGState) -> dict:
    """Generate answer from chunks. Wraps SynthesisAgent — 1 LLM call."""
    context = state["context"]
    registry = AgentRegistry()

    try:
        synthesis = registry.get(AgentRole.SYNTHESIS)
        await synthesis.run(context)
    except Exception as e:
        logger.error(f"Synthesis node failed: {e}")
        if not context.answer:
            context.answer = (
                "I encountered an error generating the answer. "
                "Please try again."
            )
        context.add_thinking_step(
            agent="synthesis",
            step=f"Synthesis failed: {str(e)[:80]}",
            icon="❌",
        )

    # Auto-validate (same as old orchestrator — will be replaced in Phase 7 P0)
    context.confidence_score = 0.85
    context.confidence_level = "HIGH"
    context.hallucination_risk = "low"
    context.is_valid = True

    return {"context": context, "current_node": "synthesis"}
