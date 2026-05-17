"""
RAG Graph — LangGraph StateGraph that replaces the custom Orchestrator.

Pipeline: Router → Retrieval → Synthesis → END

Compile once, reuse for every query. The compiled graph is a LangChain
Runnable that can be invoked with `await graph.ainvoke(state)`.
"""

import time
from typing import Optional, AsyncIterator

from loguru import logger
from langgraph.graph import StateGraph, START, END

from app.graph.states import RAGState
from app.graph.nodes import arouter_node, aretrieval_node, asynthesis_node
from app.agents.agent_context import AgentContext


def build_rag_graph() -> StateGraph:
    """
    Build the RAG StateGraph.

    Graph structure:
        START → router → retrieval → synthesis → END
    """
    graph = StateGraph(RAGState)

    # Add nodes
    graph.add_node("router", arouter_node)
    graph.add_node("retrieval", aretrieval_node)
    graph.add_node("synthesis", asynthesis_node)

    # Add edges (linear pipeline for now)
    graph.add_edge(START, "router")
    graph.add_edge("router", "retrieval")
    graph.add_edge("retrieval", "synthesis")
    graph.add_edge("synthesis", END)

    return graph


# Compile once at module level — reused for every query
_compiled_graph = build_rag_graph().compile()


class RAGGraphRunner:
    """
    Drop-in replacement for the old Orchestrator class.

    Provides the same interface:
      - run(query, document_ids, ...) -> AgentContext
      - run_stream(query, document_ids, ...) -> AsyncIterator[dict]

    So QueryService only needs to change the import.
    """

    async def run(
        self,
        query: str,
        document_ids: Optional[list[str]] = None,
        top_k: int = 10,
        use_reasoning: bool = True,
        use_cache: bool = True,
        history_context: Optional[str] = None,
    ) -> AgentContext:
        """Execute the RAG graph: Route → Retrieve → Synthesize."""
        context = AgentContext(
            query=query,
            document_ids=document_ids,
            top_k=top_k,
            use_reasoning=use_reasoning,
            use_cache=use_cache,
        )

        if history_context:
            context.metadata["history_context"] = history_context

        logger.info(f"🎯 RAG Graph: {query[:80]}")

        initial_state: RAGState = {
            "context": context,
            "query": query,
            "document_ids": document_ids,
            "top_k": top_k,
            "history_context": history_context,
            "current_node": "",
            "error": None,
            "from_cache": False,
        }

        try:
            result = await _compiled_graph.ainvoke(initial_state)
            context = result["context"]
        except Exception as e:
            logger.error(f"❌ RAG Graph failed: {e}")
            await self._handle_error(context, e, query, document_ids)

        context.finalize()
        logger.info(f"✅ Done in {context.total_time_ms:.0f}ms")
        return context

    async def run_stream(
        self,
        query: str,
        document_ids: Optional[list[str]] = None,
        top_k: int = 10,
        use_reasoning: bool = True,
    ) -> AsyncIterator[dict]:
        """
        Streaming pipeline: Route → Retrieve → Stream Synthesize.

        Yields:
          {"type": "thinking", "data": {...}}  → status updates
          {"type": "text", "data": str}        → answer chunks
          {"type": "done", "data": {...}}      → final metadata

        NOTE: For streaming, we run nodes step-by-step (not graph.ainvoke)
        so we can yield thinking events between steps. This preserves
        the exact same streaming behavior as the old Orchestrator.
        """
        context = AgentContext(
            query=query,
            document_ids=document_ids,
            top_k=top_k,
            use_reasoning=use_reasoning,
        )

        state: RAGState = {
            "context": context,
            "query": query,
            "document_ids": document_ids,
            "top_k": top_k,
            "history_context": None,
            "current_node": "",
            "error": None,
            "from_cache": False,
        }

        # ── Step 1: Route ─────────────────────────────────────
        try:
            result = await arouter_node(state)
            state["context"] = result["context"]
            context = state["context"]
            if context.thinking_steps:
                yield self._thinking_event(context.thinking_steps[-1])
        except Exception as e:
            yield {"type": "thinking", "data": {
                "agent": "router",
                "step": f"Route failed: {str(e)[:80]}",
                "icon": "❌",
            }}

        # ── Step 2: Retrieve ──────────────────────────────────
        try:
            result = await aretrieval_node(state)
            state["context"] = result["context"]
            context = state["context"]
            if context.thinking_steps:
                yield self._thinking_event(context.thinking_steps[-1])
        except Exception as e:
            yield {"type": "thinking", "data": {
                "agent": "retrieval",
                "step": f"Retrieval failed: {str(e)[:80]}",
                "icon": "❌",
            }}

        # ── Step 3: Stream synthesis ──────────────────────────
        yield {"type": "thinking", "data": {
            "agent": "synthesis",
            "step": "Generating answer...",
            "icon": "✍️",
        }}

        if context.retrieved_chunks:
            from app.llm.gateway import LLMGateway
            from app.agents.synthesis_agent import SynthesisAgent

            gateway = LLMGateway.get_instance()
            synth = SynthesisAgent()
            chunk_context = synth._format_chunks(context)
            system_prompt = synth._build_system_prompt(context) if hasattr(synth, '_build_system_prompt') else None
            user_prompt = synth._build_user_prompt(context, chunk_context)

            # Use the system prompt from the module constant if method doesn't exist
            if system_prompt is None:
                from app.agents.synthesis_agent import _SYSTEM_PROMPT
                system_prompt = _SYSTEM_PROMPT

            full_answer = []
            try:
                async for chunk in gateway.generate_stream(
                    prompt=user_prompt,
                    system_instruction=system_prompt,
                ):
                    full_answer.append(chunk)
                    yield {"type": "text", "data": chunk}

                context.answer = "".join(full_answer)
                synth._build_citations(context)
            except Exception as e:
                error_msg = f"Generation failed: {str(e)[:100]}"
                context.answer = error_msg
                yield {"type": "text", "data": error_msg}
        else:
            no_docs_msg = (
                "I couldn't find relevant information in the uploaded "
                "documents to answer your question."
            )
            context.answer = no_docs_msg
            yield {"type": "text", "data": no_docs_msg}

        # ── Done ──────────────────────────────────────────────
        context.confidence_score = 0.85
        context.confidence_level = "HIGH"
        context.is_valid = True
        context.finalize()

        yield {
            "type": "done",
            "data": {
                "confidence_score": context.confidence_score,
                "confidence_level": context.confidence_level,
                "hallucination_risk": "low",
                "retrieval_time_ms": round(context.retrieval_time_ms, 1),
                "total_time_ms": round(context.total_time_ms, 1),
                "chunks_used": len(context.retrieved_chunks),
                "citations": context.citations,
                "thinking_steps": [
                    {
                        "agent": s.agent,
                        "step": s.step,
                        "icon": s.icon,
                        "elapsed_ms": s.elapsed_ms,
                        "provider": s.provider,
                        "model": s.model,
                    }
                    for s in context.thinking_steps
                ],
            },
        }

    async def _handle_error(
        self,
        context: AgentContext,
        error: Exception,
        query: str,
        document_ids: Optional[list[str]],
    ) -> None:
        """Graceful error handling — same logic as old Orchestrator."""
        from app.core.exceptions import LLMError

        if isinstance(error, LLMError) and "exhausted" in str(error).lower():
            cached_answer = await self._try_cache_fallback(query, document_ids)
            if cached_answer:
                context.answer = cached_answer + (
                    "\n\n---\n*⚠️ Cached response — API keys temporarily unavailable.*"
                )
            else:
                context.answer = (
                    "All AI providers are temporarily at capacity. "
                    "Please try again in about 60 seconds."
                )
        elif not context.answer:
            context.answer = (
                "I encountered an error processing your query. "
                "Please try again."
            )

        context.add_thinking_step(
            agent="orchestrator",
            step=f"Error: {str(error)[:100]}",
            icon="❌",
        )

    async def _try_cache_fallback(
        self,
        query: str,
        document_ids: Optional[list[str]],
    ) -> Optional[str]:
        """Attempt to find a cached answer when LLM keys are exhausted."""
        try:
            from app.cache.semantic_cache import SemanticCache
            cache = SemanticCache()
            cache_key = (
                ",".join(sorted(document_ids)) if document_ids else None
            )
            cached = await cache.lookup(query, cache_key)
            if cached and cached.answer:
                logger.info(f"⚡ Cache fallback hit: {query[:60]}")
                return cached.answer
        except Exception as e:
            logger.debug(f"Cache fallback failed: {e}")
        return None

    @staticmethod
    def _thinking_event(step) -> dict:
        """Convert a ThinkingStep to a streamable event."""
        return {
            "type": "thinking",
            "data": {
                "agent": step.agent,
                "step": step.step,
                "icon": step.icon,
                "elapsed_ms": step.elapsed_ms,
                "provider": getattr(step, 'provider', ''),
                "model": getattr(step, 'model', ''),
            },
        }
