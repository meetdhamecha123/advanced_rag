"""
RAG Graph — LangGraph StateGraph that replaces the custom Orchestrator.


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
from app.graph.nodes import (
    aintent_parser_node,
    arouter_node,
    areasoning_node,
    adecomposition_node,
    aretrieval_node,
    asynthesis_node,
    avalidator_node,
)
from app.agents.agent_context import AgentContext


def build_rag_graph() -> StateGraph:
    """
    Build the RAG StateGraph.

    Graph structure (Phase 2):
        START → intent_parser → router → reasoning → decomposition
              → retrieval → synthesis → validator → END

    The intent_parser node runs first and sets context.parsed_tasks.
    For multi-task queries the RAGGraphRunner._run_dag() path takes over
    AFTER the graph returns — the graph itself always runs linearly.
    """
    graph = StateGraph(RAGState)

    # Add nodes
    graph.add_node("intent_parser", aintent_parser_node)   # Phase 2
    graph.add_node("router", arouter_node)
    graph.add_node("reasoning", areasoning_node)
    graph.add_node("decomposition", adecomposition_node)
    graph.add_node("retrieval", aretrieval_node)
    graph.add_node("synthesis", asynthesis_node)
    graph.add_node("validator", avalidator_node)

    # Add edges — intent_parser runs first, then linear pipeline
    graph.add_edge(START, "intent_parser")
    graph.add_edge("intent_parser", "router")
    graph.add_edge("router", "reasoning")
    graph.add_edge("reasoning", "decomposition")
    graph.add_edge("decomposition", "retrieval")
    graph.add_edge("retrieval", "synthesis")
    graph.add_edge("synthesis", "validator")
    graph.add_edge("validator", END)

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
        """Execute the RAG graph: IntentParse → Route → Retrieve → Synthesize."""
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

            # Phase 2: if the intent parser found multiple tasks,
            # run the DAG executor to fill retrieved_chunks properly
            if context.is_multi_task and context.parsed_tasks:
                logger.info(f"⚡ Multi-task detected ({len(context.parsed_tasks)} tasks) — switching to DAG")
                context = await self._run_dag(context)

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

        # Run intent parser first to detect multi-task queries
        from app.graph.nodes import aintent_parser_node as _ip_node
        try:
            result = await _ip_node(state)
            state["context"] = result["context"]
            context = state["context"]
            if context.thinking_steps:
                yield self._thinking_event(context.thinking_steps[-1])
        except Exception as e:
            logger.warning(f"IntentParser failed in stream: {e}")

        # Phase 2: branch to DAG for multi-task queries
        if context.is_multi_task and context.parsed_tasks:
            logger.info(f"⚡ Stream: multi-task DAG ({len(context.parsed_tasks)} tasks)")
            async for event in self._run_dag_stream(context):
                yield event
            return

        # Single-task: use the existing linear streaming pipeline
        async for event in self._run_stream_v2(state):
            yield event
        return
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

    async def _run_stream_v2(self, state: RAGState) -> AsyncIterator[dict]:
        """Streaming version of the full agent workflow."""
        context = state["context"]

        for node_name, node_fn in (
            ("router", arouter_node),
            ("reasoning", areasoning_node),
            ("decomposition", adecomposition_node),
            ("retrieval", aretrieval_node),
        ):
            try:
                result = await node_fn(state)
                state["context"] = result["context"]
                context = state["context"]
                if context.thinking_steps:
                    yield self._thinking_event(context.thinking_steps[-1])
            except Exception as e:
                yield {"type": "thinking", "data": {
                    "agent": node_name,
                    "step": f"{node_name.title()} failed: {str(e)[:80]}",
                    "icon": "⚠️",
                }}

        yield {"type": "thinking", "data": {
            "agent": "synthesis",
            "step": "Generating answer...",
            "icon": "✍️",
        }}

        if context.retrieved_chunks:
            from app.agents.synthesis_agent import SynthesisAgent, _SYSTEM_PROMPT
            from app.llm.gateway import LLMGateway

            gateway = LLMGateway.get_instance()
            synth = SynthesisAgent()
            chunk_context = synth._format_chunks(context)
            user_prompt = synth._build_user_prompt(context, chunk_context)
            full_answer: list[str] = []

            try:
                async for chunk in gateway.generate_stream(
                    prompt=user_prompt,
                    system_instruction=_SYSTEM_PROMPT,
                ):
                    full_answer.append(chunk)
                    yield {"type": "text", "data": chunk}

                context.answer = synth._strip_citations("".join(full_answer).strip())
                synth._build_citations(context)
            except Exception as e:
                context.answer = f"Generation failed: {str(e)[:100]}"
                yield {"type": "text", "data": context.answer}
        else:
            context.answer = (
                "I couldn't find relevant information in the uploaded "
                "documents to answer your question."
            )
            yield {"type": "text", "data": context.answer}

        try:
            result = await avalidator_node(state)
            state["context"] = result["context"]
            context = state["context"]
            if context.thinking_steps:
                yield self._thinking_event(context.thinking_steps[-1])
        except Exception as e:
            context.confidence_score = context.confidence_score or 0.5
            context.confidence_level = context.confidence_level or "MEDIUM"
            context.hallucination_risk = context.hallucination_risk or "unknown"
            context.confidence_reason = (
                context.confidence_reason
                or "Validation was unavailable; answer returned with caution."
            )
            yield {"type": "thinking", "data": {
                "agent": "validator",
                "step": f"Validation unavailable: {str(e)[:80]}",
                "icon": "⚠️",
            }}

        context.finalize()
        yield {
            "type": "done",
            "data": {
                "confidence_score": context.confidence_score,
                "confidence_level": context.confidence_level,
                "hallucination_risk": context.hallucination_risk,
                "confidence_reason": context.confidence_reason,
                "retrieval_time_ms": round(context.retrieval_time_ms, 1),
                "generation_time_ms": round(context.generation_time_ms, 1),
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

    # ── Phase 2: DAG execution ────────────────────────────────────────────

    async def _run_dag(self, context: AgentContext) -> AgentContext:
        """
        Execute parsed tasks as a DAG with parallel wave execution.

        Called by run() when context.is_multi_task is True.
        Merges results back into context.retrieved_chunks for synthesis.

        Returns the updated context, ready for synthesis.
        """
        from app.orchestration.task_planner import TaskPlanner
        from app.orchestration.result_store import ResultStore
        from app.orchestration.executor import WaveExecutor

        planner = TaskPlanner()
        graph = planner.build_graph(context.parsed_tasks)

        executor = WaveExecutor()
        result_store = ResultStore()
        await executor.execute_graph(graph, result_store, context)

        # Merge parallel results back into context
        context.retrieved_chunks = result_store.get_all_chunks()

        # Attach DB results as metadata for synthesis to use
        db_results = result_store.get_db_results()
        if db_results:
            context.metadata["db_results"] = db_results
            # Build a combined answer from DB results for synthesis context
            db_answers = "\n\n".join(
                f"[DB Query {i+1}]: {r.answer}"
                for i, r in enumerate(db_results)
                if r.answer
            )
            if db_answers:
                context.metadata["db_answer_context"] = db_answers

        summary = result_store.summary()
        logger.info(
            f"⚡ DAG complete: {summary['success']}/{summary['total']} tasks succeeded, "
            f"{len(context.retrieved_chunks)} chunks collected"
        )
        return context

    async def _run_dag_stream(self, context: AgentContext) -> AsyncIterator[dict]:
        """
        Streaming DAG execution path for multi-task queries.

        Yields thinking events as waves execute, then streams the synthesized answer.
        """
        from app.orchestration.task_planner import TaskPlanner
        from app.orchestration.result_store import ResultStore
        from app.orchestration.executor import WaveExecutor

        planner = TaskPlanner()
        graph = planner.build_graph(context.parsed_tasks)
        result_store = ResultStore()
        executor = WaveExecutor()

        # execute_graph adds thinking steps to context — yield them as we go
        prev_step_count = len(context.thinking_steps)
        await executor.execute_graph(graph, result_store, context)

        # Yield all new thinking steps added during DAG execution
        for step in context.thinking_steps[prev_step_count:]:
            yield self._thinking_event(step)

        # Merge results
        context.retrieved_chunks = result_store.get_all_chunks()
        db_results = result_store.get_db_results()
        if db_results:
            context.metadata["db_results"] = db_results
            db_answers = "\n\n".join(
                f"[DB Query {i+1}]: {r.answer}"
                for i, r in enumerate(db_results)
                if r.answer
            )
            if db_answers:
                context.metadata["db_answer_context"] = db_answers

        # Stream synthesis using the merged results
        yield {"type": "thinking", "data": {
            "agent": "synthesis",
            "step": f"Synthesizing answer from {len(context.retrieved_chunks)} chunks "
                    f"+ {len(db_results)} DB results...",
            "icon": "✍️",
        }}

        if context.retrieved_chunks or db_results:
            from app.agents.synthesis_agent import SynthesisAgent, _SYSTEM_PROMPT
            from app.llm.gateway import LLMGateway

            gateway = LLMGateway.get_instance()
            synth = SynthesisAgent()
            chunk_context = synth._format_chunks(context)

            # Append DB answers to synthesis context if available
            db_ctx = context.metadata.get("db_answer_context", "")
            if db_ctx:
                chunk_context = f"{chunk_context}\n\nDatabase Query Results:\n{db_ctx}"

            user_prompt = synth._build_user_prompt(context, chunk_context)
            full_answer: list[str] = []

            try:
                async for chunk in gateway.generate_stream(
                    prompt=user_prompt,
                    system_instruction=_SYSTEM_PROMPT,
                ):
                    full_answer.append(chunk)
                    yield {"type": "text", "data": chunk}

                context.answer = synth._strip_citations("".join(full_answer).strip())
                synth._build_citations(context)
            except Exception as e:
                context.answer = f"Generation failed: {str(e)[:100]}"
                yield {"type": "text", "data": context.answer}
        else:
            context.answer = (
                "I couldn't find relevant information to answer your question. "
                "Please try rephrasing or uploading relevant documents."
            )
            yield {"type": "text", "data": context.answer}

        context.finalize()
        yield {
            "type": "done",
            "data": {
                "confidence_score": context.confidence_score or 0.8,
                "confidence_level": context.confidence_level or "HIGH",
                "hallucination_risk": context.hallucination_risk or "low",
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
                        "provider": getattr(s, "provider", ""),
                        "model": getattr(s, "model", ""),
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
