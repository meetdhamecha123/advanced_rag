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
from app.llm.task_router import TaskType
from app.config.settings import get_settings


def should_retry_synthesis(state: RAGState) -> str:
    """
    Conditional routing function for the validator → synthesis loop.

    Routes back to "synthesis" if:
      - The answer failed validation (is_valid == False)
      - Validation actually judged something (see below)
      - We haven't hit the max retry limit

    Otherwise routes to END.
    """
    ctx = state["context"]
    # Nothing to judge (no answer / no sources) — synthesis cannot fix that, so
    # retrying just spends LLM calls to reach the same empty result.
    if ctx.metadata.get("validation_unretryable"):
        return "done"
    if not ctx.is_valid and ctx.synthesis_attempts < ctx.max_synthesis_attempts:
        return "retry"
    return "done"


def build_rag_graph() -> StateGraph:
    """
    Build the RAG StateGraph.

    Graph structure:
        START → intent_parser → router → reasoning → decomposition
              → retrieval → synthesis → validator → (conditional)
                                                     ├─ retry → synthesis
                                                     └─ done  → END

    The validator → synthesis loop retries up to max_synthesis_attempts
    times when confidence is below threshold. Each retry includes the
    validator's rejection reason as feedback for the LLM.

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

    # Add edges — linear pipeline with a conditional loop at the end
    graph.add_edge(START, "intent_parser")
    graph.add_edge("intent_parser", "router")
    graph.add_edge("router", "reasoning")
    graph.add_edge("reasoning", "decomposition")
    graph.add_edge("decomposition", "retrieval")
    graph.add_edge("retrieval", "synthesis")
    graph.add_edge("synthesis", "validator")

    # Conditional edge: validator can loop back to synthesis or end
    graph.add_conditional_edges(
        "validator",
        should_retry_synthesis,
        {
            "retry": "synthesis",  # Loop back for re-synthesis
            "done": END,           # Accept answer and finish
        },
    )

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
            "synthesis_attempts": 0,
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
        model_override: Optional[str] = None,
        history_context: Optional[str] = None,
    ) -> AsyncIterator[dict]:
        """
        Streaming pipeline: Route → Retrieve → Stream Synthesize.

        Yields:
          {"type": "thinking", "data": {...}}  → status updates
          {"type": "text", "data": str}        → answer chunks
          {"type": "done", "data": {...}}      → final metadata

        ``history_context`` is the earlier turns of this conversation, rendered by
        ChatService. It reaches synthesis through ``context.metadata`` (exactly as in
        the non-streaming ``run()``) and is deliberately kept OUT of the retrieval
        query, so prior turns inform the answer without polluting the vector search.

        NOTE: For streaming, we run nodes step-by-step (not graph.ainvoke)
        so we can yield thinking events between steps. This preserves
        the exact same streaming behavior as the old Orchestrator.
        """
        context = AgentContext(
            query=query,
            document_ids=document_ids,
            top_k=top_k,
            use_reasoning=use_reasoning,
            model_override=model_override,
        )

        # SynthesisAgent reads this key. It used to be dropped on the streaming path
        # (the state below hardcoded None and the parameter did not exist), so the chat
        # UI — which only ever streams — had NO memory: every follow-up was answered as
        # a brand-new conversation ("I don't have access to your previous questions").
        if history_context:
            context.metadata["history_context"] = history_context

        state: RAGState = {
            "context": context,
            "query": query,
            "document_ids": document_ids,
            "top_k": top_k,
            "history_context": history_context,
            "current_node": "",
            "error": None,
            "from_cache": False,
            "synthesis_attempts": 0,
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

    async def _run_stream_v2(self, state: RAGState) -> AsyncIterator[dict]:
        """Streaming version of the full agent workflow.

        Supports the re-synthesis loop: after validation, if confidence
        is below threshold and retries remain, re-runs synthesis + validation.
        """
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

        # ── Exhaustive sweep for enumeration questions ────────────────────
        # "List ALL types of X" cannot be answered by ranked retrieval: any top_k is
        # a cutoff, and the model can't tell a truncated context from a complete one,
        # so it reports the subset as the whole ("the document contains only these 4").
        # Here we cover every chunk instead of ranking, and hand synthesis a verified
        # inventory to format.
        from app.pipelines.retrieval.enumerator import (
            enumerate_document, is_enumeration_query,
        )

        _q = context.query
        _doc_ids = context.document_ids
        if is_enumeration_query(_q):
            yield {"type": "thinking", "data": {
                "agent": "retrieval",
                "step": "Enumeration question — sweeping the full document for completeness",
                "icon": "🔢",
            }}
            try:
                enum = await enumerate_document(
                    query=_q,
                    document_ids=_doc_ids,
                    model=None,          # cheap tier; this is extraction, not reasoning
                )
            except Exception as e:
                enum = None
                logger.warning(f"enumeration sweep failed, using ranked context: {e}")

            if enum and enum.ok and enum.items:
                context.metadata["enumeration"] = {
                    "items": enum.items,
                    "count": enum.count,
                    "chunks_scanned": enum.chunks_scanned,
                    "truncated": enum.truncated,
                }
                yield {"type": "thinking", "data": {
                    "agent": "retrieval",
                    "step": (f"Swept {enum.chunks_scanned} chunks in {enum.batches} batches "
                             f"— found {enum.count} distinct items"),
                    "icon": "🔢",
                }}

        # ── Synthesis + Validation loop (max max_synthesis_attempts) ──────
        for attempt in range(context.max_synthesis_attempts):
            is_retry = attempt > 0

            if is_retry:
                yield {"type": "thinking", "data": {
                    "agent": "synthesis",
                    "step": f"Re-synthesizing answer (attempt {attempt + 1}/{context.max_synthesis_attempts}) — {context.confidence_reason[:60]}",
                    "icon": "🔄",
                }}
            else:
                yield {"type": "thinking", "data": {
                    "agent": "synthesis",
                    "step": "Generating answer...",
                    "icon": "✍️",
                }}

            # ── Synthesis ─────────────────────────────────────────────────
            if context.retrieved_chunks:
                from app.agents.synthesis_agent import SynthesisAgent
                from app.llm.gateway import LLMGateway
                from app.llm.prompt_templates.synthesis import SYNTHESIS_SYSTEM_PROMPT

                gateway = LLMGateway.get_instance()
                synth = SynthesisAgent()
                chunk_context = synth._format_chunks(context)
                user_prompt = synth._build_user_prompt(context, chunk_context)

                # Enumeration: the swept inventory is AUTHORITATIVE over the ranked
                # chunks, which are only a relevance sample. Without this the model
                # re-derives the list from a partial context and drops real items.
                _enum = context.metadata.get("enumeration")
                if _enum and _enum.get("items"):
                    _listing = "\n".join(f"- {i}" for i in _enum["items"])
                    _coverage = (
                        "This inventory was built by scanning EVERY chunk of the "
                        f"document ({_enum['chunks_scanned']} chunks), so it is complete."
                        if not _enum.get("truncated") else
                        "This inventory covers the first "
                        f"{_enum['chunks_scanned']} chunks of a very large document; "
                        "say explicitly that it may be partial."
                    )
                    user_prompt = (
                        f"VERIFIED COMPLETE INVENTORY ({_enum['count']} items found).\n"
                        f"{_coverage}\n\n{_listing}\n\n"
                        "Use EXACTLY these items — do not add, drop, merge or rename any. "
                        "Format them as the user asked. Do NOT claim the document "
                        "contains fewer items than listed above.\n\n"
                        f"{user_prompt}"
                    )

                # On retry: prepend the reason the previous answer was rejected.
                # A satisfaction directive names the specific gaps, so it is far more
                # actionable than the faithfulness score and takes precedence.
                _sat_directive = context.metadata.pop("satisfaction_directive", "")
                if is_retry and _sat_directive:
                    user_prompt = f"{_sat_directive}\n\n{user_prompt}"
                elif is_retry and context.confidence_reason:
                    user_prompt = (
                        f"FEEDBACK ON PREVIOUS ANSWER: Your previous answer was rejected "
                        f"(confidence={context.confidence_score:.2f}, reason: {context.confidence_reason}). "
                        f"Please provide a more accurate, well-grounded answer.\n\n"
                        f"{user_prompt}"
                    )
                if is_retry:
                    # Reset for this attempt
                    context.confidence_score = 0.0
                    context.confidence_reason = ""
                    context.is_valid = True

                context.synthesis_attempts += 1
                full_answer: list[str] = []

                try:
                    async for chunk in gateway.generate_stream(
                        prompt=user_prompt,
                        system_instruction=SYNTHESIS_SYSTEM_PROMPT,
                        task_type=TaskType.SYNTHESIZE,
                        # The streamed answer is what the user actually reads, so the
                        # per-question tier MUST apply here too — otherwise picking a
                        # model would change the reasoning steps but not the answer.
                        **({"model_override": context.model_override}
                           if context.model_override else {}),
                    ):
                        full_answer.append(chunk)
                        # Only stream text on first attempt (retries overwrite silently)
                        if not is_retry:
                            yield {"type": "text", "data": chunk}

                    context.answer = synth._strip_citations("".join(full_answer).strip())
                    synth._build_citations(context)

                    # On retry, stream the replacement answer
                    if is_retry:
                        yield {"type": "text_replace", "data": context.answer}

                except Exception as e:
                    context.answer = f"Generation failed: {str(e)[:100]}"
                    yield {"type": "text", "data": context.answer}
                    break  # Don't retry on synthesis errors
            else:
                context.answer = (
                    "I couldn't find relevant information in the uploaded "
                    "documents to answer your question."
                )
                yield {"type": "text", "data": context.answer}
                break  # No chunks = no point retrying

            # ── Answer-satisfaction check ─────────────────────────────────
            # Runs INDEPENDENTLY of the faithfulness validator below, because it asks a
            # different question: not "is this grounded?" but "did this answer what was
            # asked?". A request for every chapter that comes back with one chapter is
            # perfectly grounded and completely useless — faithfulness passes it.
            #
            # The deterministic half is free and cannot hallucinate; the LLM half only
            # runs on genuinely complex requests. Both fail OPEN, so a judge outage can
            # never cost the user an answer that was already written.
            _last_attempt = attempt >= context.max_synthesis_attempts - 1
            if (
                getattr(get_settings(), "rag_check_satisfaction", True)
                and context.answer
                and not _last_attempt
            ):
                from app.agents.satisfaction import check_answer

                _inv = context.metadata.get("enumeration") or {}
                sat = await check_answer(
                    context.query,
                    context.answer,
                    chunks_used=len(context.retrieved_chunks or []),
                    inventory_size=_inv.get("count") if _inv.get("items") else None,
                )
                if not sat.satisfied:
                    context.metadata["satisfaction_directive"] = sat.directive
                    context.metadata["satisfaction_gaps"] = sat.gaps
                    yield {"type": "thinking", "data": {
                        "agent": "validator",
                        "step": f"Answer misses part of the question ({sat.checked_by}) — {sat.gaps[0][:90]}",
                        "icon": "🔁",
                    }}
                    continue      # re-synthesise with the gaps named
                if sat.checked_by != "none":
                    yield {"type": "thinking", "data": {
                        "agent": "validator",
                        "step": "Answer covers the question as asked",
                        "icon": "✅",
                    }}

            # ── Validation ────────────────────────────────────────────────
            # Disabled by default (settings.rag_verify_answers). When off, the turn ends
            # as soon as the answer is written: no Validator call, no faithfulness pass,
            # no re-synthesis loop, and no ~10-15s post-answer window. The confidence /
            # hallucination fields are left unset so the UI simply omits those badges
            # rather than showing a fabricated score.
            if not get_settings().rag_verify_answers:
                context.is_valid = True
                context.confidence_score = None
                context.confidence_level = None
                context.hallucination_risk = None
                context.confidence_reason = ""
                break

            # Announce BEFORE the node runs, not after.
            #
            # Validation (+ the claim-level faithfulness pass) costs ~10-15s of LLM time
            # AFTER the answer has finished streaming. The node's own thinking step is
            # only emitted once it RETURNS, so until now the client saw a completed
            # answer followed by ~15s of total silence — which reads as a hang, and left
            # a "stop generating" button on screen the whole time. Stopping there is
            # actively destructive: the assistant message is persisted only after this
            # stream completes, so aborting discards the answer already on screen.
            yield {"type": "thinking", "data": {
                "agent": "validator",
                "step": "Verifying the answer against its sources…",
                "icon": "🔎",
            }}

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
                break  # Don't retry if validation itself fails

            # ── Check if we should retry ──────────────────────────────────
            if context.is_valid:
                break  # Answer is good enough

            # Validation bailed with nothing to judge (no answer / no retrieved
            # sources). Another synthesis pass cannot produce sources, so retrying
            # only burns LLM calls and wall-clock before returning the same result.
            if context.metadata.get("validation_unretryable"):
                logger.info("Validation had nothing to judge — not retrying synthesis")
                break

            if context.synthesis_attempts >= context.max_synthesis_attempts:
                # Accept best-effort answer
                logger.warning(
                    f"Max synthesis attempts ({context.max_synthesis_attempts}) reached — "
                    f"returning answer with confidence={context.confidence_score:.2f}"
                )
                context.is_valid = True
                break

            # Otherwise: loop continues → re-synthesis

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
                "synthesis_attempts": context.synthesis_attempts,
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
            from app.agents.synthesis_agent import SynthesisAgent
            from app.llm.gateway import LLMGateway
            from app.llm.prompt_templates.synthesis import SYNTHESIS_SYSTEM_PROMPT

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
                    system_instruction=SYNTHESIS_SYSTEM_PROMPT,
                    task_type=TaskType.SYNTHESIZE,
                    **({"model_override": context.model_override}
                       if context.model_override else {}),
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
