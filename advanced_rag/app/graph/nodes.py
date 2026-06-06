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
    """Generate answer from chunks. Wraps SynthesisAgent — 1 LLM call.

    On re-synthesis (attempt > 1), injects the validator's rejection reason
    into the context so the LLM can improve its answer.
    """
    context = state["context"]
    registry = AgentRegistry()

    # Track synthesis attempts for the re-synthesis loop
    context.synthesis_attempts += 1

    # On retry: inject validator feedback so the LLM can improve
    if context.synthesis_attempts > 1 and context.confidence_reason:
        feedback = (
            f"Your previous answer was rejected (confidence={context.confidence_score:.2f}, "
            f"reason: {context.confidence_reason}). "
            f"Please provide a more accurate, well-grounded answer."
        )
        context.metadata["synthesis_feedback"] = feedback
        context.add_thinking_step(
            agent="synthesis",
            step=f"Re-synthesizing (attempt {context.synthesis_attempts}/{context.max_synthesis_attempts}) — {context.confidence_reason[:60]}",
            icon="🔄",
        )
        logger.info(
            f"🔄 Re-synthesis attempt {context.synthesis_attempts}: {context.confidence_reason[:80]}"
        )
        # Reset validator outputs for the new attempt
        context.confidence_score = 0.0
        context.confidence_level = "UNKNOWN"
        context.hallucination_risk = "unknown"
        context.confidence_reason = ""
        context.is_valid = True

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

    return {
        "context": context,
        "current_node": "synthesis",
        "synthesis_attempts": context.synthesis_attempts,
    }


async def avalidator_node(state: RAGState) -> dict:
    """Validate groundedness and confidence. Wraps ValidatorAgent.

    Returns synthesis_attempts in the state dict so the conditional
    routing function `should_retry_synthesis` can read it.
    """
    context = state["context"]
    registry = AgentRegistry()

    try:
        validator = registry.get(AgentRole.VALIDATOR)
        await validator.run(context)

        # Log retry decision
        if not context.is_valid and context.synthesis_attempts < context.max_synthesis_attempts:
            logger.info(
                f"⚠️ Validator rejected answer (confidence={context.confidence_score:.2f}, "
                f"attempt {context.synthesis_attempts}/{context.max_synthesis_attempts}) — will retry synthesis"
            )
        elif not context.is_valid:
            logger.warning(
                f"⚠️ Validator rejected answer (confidence={context.confidence_score:.2f}) "
                f"but max attempts ({context.max_synthesis_attempts}) reached — returning as-is"
            )
            context.is_valid = True  # Accept best-effort answer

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

    return {
        "context": context,
        "current_node": "validator",
        "synthesis_attempts": context.synthesis_attempts,
    }
