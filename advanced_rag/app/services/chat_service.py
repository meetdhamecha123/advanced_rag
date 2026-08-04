"""
Chat Service — manages multi-turn conversation sessions.
Stores history in SQLite, includes recent messages in LLM context,
so Gemini understands "it", "that", "compare them", follow-ups, etc.

Token budget management:
- MAX_HISTORY_TOKENS = 2000 (controls how much history goes to LLM)
- Assistant answers are truncated to 200 chars in context
- User queries are kept in full (they're short)
- This keeps total tokens low even with many turns
"""

import json
import uuid
from typing import Optional
from datetime import datetime, timezone

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, delete

from app.db.models import ChatSession, ChatMessage
from app.services.query_service import QueryService
from app.api.v1.schemas.response import RAGResponse

# ── Token Management Constants ────────────────────────────────────────────────

# Max tokens from history to include in the contextualized query.
# This is ONLY for the history context — retrieved chunks are separate.
# Rule of thumb: 1 token ≈ 4 characters
#
# These budgets were sized for a small context window. The models now in use have a
# very large one, and the old caps were the reason the chat "forgot" mid-conversation:
# 2k tokens with EVERY past answer clipped to 200 chars left almost nothing to
# reason over, so follow-ups like "expand on that" or "what did you just say" had
# no material to work from.
MAX_HISTORY_TOKENS = 12000          # ~48k chars of history context

# Older assistant answers are summarized; the MOST RECENT one is kept in full because
# that is what follow-ups actually refer to ("expand point 3", "send that"). This
# mirrors the Agent surface, which keeps the last answer whole and trims the rest.
ASSISTANT_SUMMARY_CHARS = 1200      # older answers
LAST_ANSWER_CHARS = 12000           # most recent answer — effectively whole

# Max messages to load from DB (before token trimming)
MAX_HISTORY_MESSAGES = 40

# Token estimation: chars / AVG_CHARS_PER_TOKEN
AVG_CHARS_PER_TOKEN = 4


class ChatService:
    """
    Multi-turn chat with conversation memory and token budget management.
    
    Token budget breakdown per query:
    ┌──────────────────────────┬──────────────┐
    │ Component                │ Tokens       │
    ├──────────────────────────┼──────────────┤
    │ System prompt            │ ~300         │
    │ Chat history (capped)    │ ≤ 2,000      │
    │ Retrieved context chunks │ ~3,000-5,000 │
    │ Current user query       │ ~50-200      │
    │ Total input              │ ≤ ~7,500     │
    ├──────────────────────────┼──────────────┤
    │ Generated answer         │ ≤ 4,096      │
    │ GRAND TOTAL              │ ≤ ~11,500    │
    └──────────────────────────┴──────────────┘
    Gemini 2.5 Flash has 1M token context — we use <2% per request.
    """

    def __init__(self):
        self.query_service = QueryService()

    # ── Session CRUD ──────────────────────────────────────────────────────

    async def create_session(
        self,
        db: AsyncSession,
        title: str = "New Chat",
        document_id: Optional[str] = None,
        document_ids: Optional[list[str]] = None,
    ) -> ChatSession:
        """Create a new chat session with optional multi-document scope."""
        # Normalize: single → list
        if document_id and not document_ids:
            document_ids = [document_id]

        session = ChatSession(
            id=str(uuid.uuid4()),
            title=title,
        )
        # Use the property setter to store as JSON
        session.document_ids = document_ids or []
        db.add(session)
        await db.commit()
        await db.refresh(session)
        logger.info(f"Chat session created: {session.id} (docs: {len(document_ids or [])})")
        return session

    async def get_session(
        self, db: AsyncSession, session_id: str
    ) -> Optional[ChatSession]:
        """Get a session by ID."""
        result = await db.execute(
            select(ChatSession).where(ChatSession.id == session_id)
        )
        return result.scalar_one_or_none()

    async def list_sessions(
        self, db: AsyncSession, page: int = 1, page_size: int = 20
    ) -> tuple[list[ChatSession], int]:
        """List sessions with pagination."""
        count_result = await db.execute(
            select(func.count()).select_from(ChatSession)
        )
        total = count_result.scalar_one()

        result = await db.execute(
            select(ChatSession)
            .order_by(ChatSession.updated_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        sessions = list(result.scalars().all())
        return sessions, total

    async def delete_session(self, db: AsyncSession, session_id: str) -> bool:
        """Delete a session and all its messages."""
        session = await self.get_session(db, session_id)
        if not session:
            return False

        await db.execute(
            delete(ChatMessage).where(ChatMessage.session_id == session_id)
        )
        await db.delete(session)
        await db.commit()
        logger.info(f"Chat session deleted: {session_id}")
        return True

    # ── Message History ───────────────────────────────────────────────────

    async def get_history(
        self, db: AsyncSession, session_id: str, limit: int = MAX_HISTORY_MESSAGES
    ) -> list[ChatMessage]:
        """Get recent messages for a session (oldest first)."""
        result = await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at.desc())
            .limit(limit)
        )
        messages = list(result.scalars().all())
        messages.reverse()  # Oldest first
        return messages

    async def _save_message(
        self,
        db: AsyncSession,
        session_id: str,
        role: str,
        content: str,
        citations_json: Optional[str] = None,
        retrieval_time_ms: Optional[float] = None,
        generation_time_ms: Optional[float] = None,
        from_cache: bool = False,
        confidence_score: Optional[float] = None,
        confidence_level: Optional[str] = None,
        hallucination_risk: Optional[str] = None,
        confidence_reason: Optional[str] = None,
        thinking_steps_json: Optional[str] = None,
    ) -> ChatMessage:
        """Save a message to the session."""
        msg = ChatMessage(
            id=str(uuid.uuid4()),
            session_id=session_id,
            role=role,
            content=content,
            citations_json=citations_json,
            retrieval_time_ms=retrieval_time_ms,
            generation_time_ms=generation_time_ms,
            from_cache=1 if from_cache else 0,
            confidence_score=confidence_score,
            confidence_level=confidence_level,
            hallucination_risk=hallucination_risk,
            confidence_reason=confidence_reason,
            thinking_steps_json=thinking_steps_json,
        )
        db.add(msg)

        session = await self.get_session(db, session_id)
        if session:
            session.updated_at = datetime.now(timezone.utc)

        await db.commit()
        return msg

    # ── Token-Aware Context Building ─────────────────────────────────────

    def _estimate_tokens(self, text: str) -> int:
        """Estimate token count from text. ~4 chars per token for English."""
        return len(text) // AVG_CHARS_PER_TOKEN

    def _build_history_context(self, history: list[ChatMessage]) -> str:
        """
        Build a token-budgeted history context string.
        
        Strategy:
        - Start from the MOST RECENT messages (highest value)
        - User queries: included in full (they're short, and they ARE the memory the
          user asks about — "what was my previous question?")
        - The LATEST assistant answer: kept whole (follow-ups refer to it)
        - Older assistant answers: trimmed to ASSISTANT_SUMMARY_CHARS
        - Stop when we hit MAX_HISTORY_TOKENS
        """
        if not history:
            return ""

        # Index of the most recent assistant message — the one kept in full.
        last_assistant_idx = next(
            (i for i in range(len(history) - 1, -1, -1) if history[i].role == "assistant"),
            None,
        )

        # Process from most recent to oldest
        context_parts: list[str] = []
        tokens_used = 0

        # Walk backwards (most recent first)
        for idx in range(len(history) - 1, -1, -1):
            msg = history[idx]
            if msg.role == "user":
                line = f"User: {msg.content}"
            else:
                cap = LAST_ANSWER_CHARS if idx == last_assistant_idx else ASSISTANT_SUMMARY_CHARS
                summary = msg.content[:cap]
                if len(msg.content) > cap:
                    summary += "..."
                line = f"Assistant: {summary}"

            line_tokens = self._estimate_tokens(line)

            # Check if adding this message would exceed budget
            if tokens_used + line_tokens > MAX_HISTORY_TOKENS:
                break

            context_parts.append(line)
            tokens_used += line_tokens

        # Reverse back to chronological order
        context_parts.reverse()

        logger.debug(
            f"History context: {len(context_parts)} messages, ~{tokens_used} tokens"
        )

        return "\n".join(context_parts)

    # ── Multi-Turn Chat Query ─────────────────────────────────────────────

    async def chat(
        self,
        db: AsyncSession,
        session_id: str,
        query: str,
        document_ids: Optional[list[str]] = None,
        top_k: int = 10,
        use_reasoning: bool = True,
        use_cache: bool = True,
    ) -> RAGResponse:
        """
        Send a message in a chat session with token-managed history.
        
        Args:
            document_ids: Override session document scope for this query.
                          If None, uses the session's document_ids.
        """
        session = await self.get_session(db, session_id)
        if not session:
            raise ValueError(f"Chat session not found: {session_id}")

        # Determine document scope: per-message override > session scope
        effective_doc_ids = document_ids or session.document_ids or None

        # Load conversation history
        history = await self.get_history(db, session_id)

        # Build history string for LLM context (NOT used for retrieval)
        history_context = self._build_history_context(history) if history else None

        logger.info(
            f"💬 Chat ({len(history)} turns, "
            f"{len(effective_doc_ids or [])} docs): {query[:60]}"
        )

        # Save user message
        await self._save_message(db, session_id, "user", query)

        # Run the RAG pipeline with the ORIGINAL query for retrieval
        # History is passed separately so it doesn’t corrupt the search query
        try:
            response = await self.query_service.query(
                query=query,
                document_ids=effective_doc_ids,
                top_k=top_k,
                use_reasoning=use_reasoning,
                use_cache=use_cache,
                history_context=history_context,
            )
        except Exception as e:
            logger.error(f"Chat query failed: {e}")
            response = RAGResponse(
                query=query,
                answer=(
                    "I could not complete that request because an internal "
                    "service failed. Your message was saved, so you can retry."
                ),
                citations=[],
                retrieval_time_ms=0,
                generation_time_ms=0,
                total_time_ms=0,
                from_cache=False,
                document_ids=effective_doc_ids,
                confidence_score=0.0,
                confidence_level="LOW",
                hallucination_risk="unknown",
                confidence_reason=str(e)[:200],
                thinking_steps=[{
                    "agent": "chat",
                    "step": f"Pipeline failed: {str(e)[:100]}",
                    "icon": "❌",
                }],
            )

        # Save assistant response
        citations_json = json.dumps(
            [c.model_dump() for c in response.citations]
        ) if response.citations else None

        thinking_steps_json = json.dumps(response.thinking_steps) if response.thinking_steps else None

        await self._save_message(
            db=db,
            session_id=session_id,
            role="assistant",
            content=response.answer,
            citations_json=citations_json,
            retrieval_time_ms=response.retrieval_time_ms,
            generation_time_ms=response.generation_time_ms,
            from_cache=response.from_cache,
            confidence_score=response.confidence_score,
            confidence_level=response.confidence_level,
            hallucination_risk=response.hallucination_risk,
            confidence_reason=response.confidence_reason,
            thinking_steps_json=thinking_steps_json,
        )

        # Auto-title the session from the first query
        if session.title == "New Chat" and len(history) == 0:
            session.title = query[:100]
            await db.commit()

        return response

    async def chat_stream(
        self,
        db: AsyncSession,
        session_id: str,
        query: str,
        document_ids: Optional[list[str]] = None,
        top_k: int = 10,
        use_reasoning: bool = True,
        model_mode: str = "auto",
    ):
        """
        Streaming version of chat() — yields SSE events in real-time.

        Yields:
          {"type": "thinking", "data": {...}}  → live agent status updates
          {"type": "text", "data": str}        → answer chunks
          {"type": "done", "data": {...}}      → final metadata

        After streaming completes, saves messages to DB.
        """
        from app.graph.rag_graph import RAGGraphRunner

        session = await self.get_session(db, session_id)
        if not session:
            raise ValueError(f"Chat session not found: {session_id}")

        effective_doc_ids = document_ids or session.document_ids or None

        # Load conversation history
        history = await self.get_history(db, session_id)
        history_context = self._build_history_context(history) if history else None

        logger.info(
            f"💬 Chat Stream ({len(history)} turns, "
            f"{len(effective_doc_ids or [])} docs): {query[:60]}"
        )

        # Save user message first
        await self._save_message(db, session_id, "user", query)

        # Resolve the model tier ONCE per question, before the graph runs, so every
        # generative stage in this turn uses the same brain. Deciding per-stage would
        # let one answer be part-Haiku part-Opus, which makes quality non-reproducible.
        from app.orchestration.model_router import get_model_router

        routing = await get_model_router().route(query, deep=False, mode=model_mode)
        logger.info(f"🧬 Chat model · {routing.tier} ({routing.reason}) → {routing.model}")

        # Run the streaming RAG pipeline
        runner = RAGGraphRunner()
        full_answer = []
        final_meta = {}

        async for event in runner.run_stream(
            query=query,
            document_ids=effective_doc_ids,
            top_k=top_k,
            use_reasoning=use_reasoning,
            model_override=routing.model,
            # Prior turns — computed above but previously never forwarded, which is why
            # a follow-up ("what was my previous question?") was answered as if the
            # conversation had just started. Kept separate from the retrieval query.
            history_context=history_context,
        ):
            if event["type"] == "text":
                full_answer.append(event["data"])
            elif event["type"] == "done":
                final_meta = event.get("data", {})

            # Yield every event to the caller
            yield event

        # Save assistant response to DB
        answer_text = "".join(full_answer)
        thinking_steps = final_meta.get("thinking_steps")
        thinking_steps_json = json.dumps(thinking_steps) if thinking_steps else None
        citations = final_meta.get("citations", [])
        citations_json = json.dumps(citations) if citations else None

        await self._save_message(
            db=db,
            session_id=session_id,
            role="assistant",
            content=answer_text,
            citations_json=citations_json,
            retrieval_time_ms=final_meta.get("retrieval_time_ms"),
            generation_time_ms=final_meta.get("total_time_ms"),
            from_cache=False,
            confidence_score=final_meta.get("confidence_score"),
            confidence_level=final_meta.get("confidence_level"),
            hallucination_risk=final_meta.get("hallucination_risk"),
            thinking_steps_json=thinking_steps_json,
        )

        # Auto-title
        if session.title == "New Chat" and len(history) == 0:
            session.title = query[:100]
            await db.commit()

    def _build_history_context_for_llm(self, history: list[ChatMessage]) -> str:
        """Build conversation history string for the synthesis LLM."""
        return self._build_history_context(history)

    def _contextualize_query(
        self, query: str, history: list[ChatMessage]
    ) -> str:
        """
        Build context string for the LLM synthesis step only.
        The ORIGINAL query is always used for retrieval.
        This string is stored in history_context, not used as the search query.
        """
        if not history:
            return ""

        history_context = self._build_history_context(history)
        return history_context
