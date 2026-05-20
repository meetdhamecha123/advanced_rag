"""
Graph Nodes — thin wrappers around existing agents.

Each node:
  1. Gets the agent from the registry
  2. Runs it with the context from state
  3. Returns the updated state

No new logic — these just bridge LangGraph's functional style
with the existing agent class instances.

Phase 2 addition: aintent_parser_node runs before arouter_node
and sets context.parsed_tasks / context.is_multi_task.
"""

from loguru import logger

from app.graph.states import RAGState
from app.agents.agent_registry import AgentRegistry
from app.agents.base_agent import AgentRole


# ── Phase 2: Intent Parser node ───────────────────────────────────────────────

async def aintent_parser_node(state: RAGState) -> dict:
    """
    Extract structured ParsedTask objects from the user query.

    Runs BEFORE the router. Sets context.parsed_tasks and context.is_multi_task.
    For simple queries: single RETRIEVE_DOCUMENTS task (zero pipeline change).
    For complex queries: multiple tasks routed to the DAG executor.
    """
    context = state["context"]
    registry = AgentRegistry()

    try:
        parser = registry.get(AgentRole.INTENT_PARSER)
        await parser.run(context)
    except Exception as e:
        logger.warning(f"IntentParser node failed ({e}), defaulting to RAG pipeline")
        from app.agents.intent_parser import ParsedTask
        if not context.parsed_tasks:
            context.parsed_tasks = [
                ParsedTask(
                    action="RETRIEVE_DOCUMENTS",
                    service="qdrant",
                    params={"query": context.query},
                )
            ]
        context.is_multi_task = False

    return {"context": context, "current_node": "intent_parser"}


# ── Existing nodes (unchanged) ────────────────────────────────────────────────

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


async def areasoning_node(state: RAGState) -> dict:
    """Analyze intent and extract search guidance. Wraps ReasoningAgent."""
    context = state["context"]
    registry = AgentRegistry()

    try:
        reasoning = registry.get(AgentRole.REASONING)
        await reasoning.run(context)
    except Exception as e:
        logger.error(f"Reasoning node failed: {e}")
        if not context.key_terms:
            context.key_terms = context.query.lower().split()[:5]
        context.add_thinking_step(
            agent="reasoning",
            step=f"Reasoning fallback: {str(e)[:80]}",
            icon="⚠️",
        )

    return {"context": context, "current_node": "reasoning"}


async def adecomposition_node(state: RAGState) -> dict:
    """Split complex questions when needed. Wraps DecompositionAgent."""
    context = state["context"]
    registry = AgentRegistry()

    try:
        decomposition = registry.get(AgentRole.DECOMPOSITION)
        await decomposition.run(context)
    except Exception as e:
        logger.error(f"Decomposition node failed: {e}")
        context.needs_decomposition = False
        context.add_thinking_step(
            agent="decomposition",
            step=f"Decomposition skipped: {str(e)[:80]}",
            icon="⚠️",
        )

    return {"context": context, "current_node": "decomposition"}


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

    return {"context": context, "current_node": "synthesis"}


async def avalidator_node(state: RAGState) -> dict:
    """Validate groundedness and confidence. Wraps ValidatorAgent."""
    context = state["context"]
    registry = AgentRegistry()

    try:
        validator = registry.get(AgentRole.VALIDATOR)
        await validator.run(context)
    except Exception as e:
        logger.error(f"Validator node failed: {e}")
        context.confidence_score = context.confidence_score or 0.5
        context.confidence_level = context.confidence_level or "MEDIUM"
        context.hallucination_risk = context.hallucination_risk or "unknown"
        context.confidence_reason = (
            context.confidence_reason
            or "Validation was unavailable; answer returned with caution."
        )
        context.is_valid = True
        context.add_thinking_step(
            agent="validator",
            step=f"Validation unavailable: {str(e)[:80]}",
            icon="⚠️",
        )

    return {"context": context, "current_node": "validator"}
