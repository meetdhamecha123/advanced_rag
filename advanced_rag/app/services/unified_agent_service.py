"""
Unified Agent Service — bridges RAG answers with MCP actions in one prompt.

This is the "flagship" integration: a single natural-language prompt such as
    "Find the Q1 report, summarize it, and email it to finance@acme.com"
flows through three stages:

    1. PLAN      — an LLM splits the prompt into (a) an optional RAG question
                   and (b) zero or more MCP action steps. Where an action needs
                   the answer (e.g. an email body), the planner emits the
                   placeholder "{{answer}}".
    2. RETRIEVE  — if the plan needs document grounding, QueryService runs the
                   full RAG pipeline → grounded answer + citations.
    3. ACT       — "{{answer}}" placeholders are filled with the RAG answer and
                   the steps are handed to the existing MCPOrchestrator, which
                   classifies each action and gates destructive ones through the
                   human-in-the-loop confirmation gate (driven by /mcp/pending
                   and /mcp/confirm) and the audit log.

Nothing here re-implements RAG or MCP — it only wires the two halves together.
"""

import json
from dataclasses import dataclass, field
from typing import Optional

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.gateway import LLMGateway
from app.llm.task_router import TaskType
from app.services.query_service import QueryService
from app.integrations.mcp.orchestrator import MCPOrchestrator
from app.observability.tracing import get_tracer

_tracer = get_tracer()


# Placeholder the planner uses to mark where the RAG answer should be injected.
ANSWER_TOKEN = "{{answer}}"


@dataclass
class UnifiedResult:
    """Combined result of a unified RAG + action run."""

    prompt: str
    answer: str = ""
    citations: list = field(default_factory=list)
    confidence_score: Optional[float] = None
    confidence_level: Optional[str] = None
    needs_rag: bool = False
    rag_query: Optional[str] = None
    planned_actions: list = field(default_factory=list)
    workflow: Optional[dict] = None  # serialized WorkflowResult, or None
    error: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "prompt": self.prompt,
            "answer": self.answer,
            "citations": self.citations,
            "confidence_score": self.confidence_score,
            "confidence_level": self.confidence_level,
            "needs_rag": self.needs_rag,
            "rag_query": self.rag_query,
            "planned_actions": self.planned_actions,
            "workflow": self.workflow,
            "error": self.error,
        }


_PLANNER_SYSTEM = """You are a planner that turns one user request into a structured plan.

The system can do TWO things:
  1. Answer questions from the user's INDEXED DOCUMENTS (RAG).
  2. Run actions on connected tools (Gmail, Drive, Docs, Sheets, Slack) via MCP.

## Available MCP actions
{catalog}

## Output
Return ONLY raw JSON (no markdown, no code fences) of the form:
{{
  "needs_rag": <true|false>,
  "rag_query": "<the question to answer from documents, or empty string>",
  "actions": [
    {{"provider": "<gmail|drive|docs|sheets|slack>", "action": "<action>", "params": {{...}}}}
  ]
}}

## Rules
1. Set "needs_rag" true when the request needs information from the user's documents
   (summarize, find, explain, analyze, "what does X say", etc.). Put the precise
   question in "rag_query".
2. "actions" is the list of tool steps to run AFTER answering. Use [] if the request
   is purely informational (no action).
3. When an action needs the answer text (e.g. an email body, a doc body, a Slack
   message, a cell value), put the literal string "{answer_token}" in that param.
   The system replaces it with the real answer before executing.
4. Infer concrete params (recipients, subjects, channels). NEVER invent IDs
   (message_id, file_id, document_id, spreadsheet_id). If an action needs a real ID
   you don't have, omit that action.
5. Choose the right action: "email X" -> gmail.send_email; "post to #chan" ->
   slack.send_message; "save to a doc" -> docs.create_document; etc.

## Examples
User: "Summarize the Q1 report and email it to finance@acme.com"
{{"needs_rag": true, "rag_query": "Summarize the Q1 report", "actions": [{{"provider": "gmail", "action": "send_email", "params": {{"to": "finance@acme.com", "subject": "Q1 Report Summary", "body": "{answer_token}"}}}}]}}

User: "What were total revenues in Q1?"
{{"needs_rag": true, "rag_query": "What were the total revenues in Q1?", "actions": []}}

User: "Post 'deploy done' to #eng on Slack"
{{"needs_rag": false, "rag_query": "", "actions": [{{"provider": "slack", "action": "send_message", "params": {{"channel": "eng", "text": "deploy done"}}}}]}}

User: "Send a random greeting message to all Slack channels"
{{"needs_rag": false, "rag_query": "", "actions": [{{"provider": "slack", "action": "broadcast_message", "params": {{"text": "Hello everyone! Hope you're all having a great day!"}}}}]}}
"""


class UnifiedAgentService:
    """Plans, retrieves, and acts — wiring RAG output into MCP workflows."""

    def __init__(self):
        self.query_service = QueryService()

    async def run(
        self,
        prompt: str,
        user_id: str = "",
        document_ids: Optional[list[str]] = None,
        db: Optional[AsyncSession] = None,
        top_k: int = 10,
        use_reasoning: bool = True,
        dry_run: bool = False,
    ) -> UnifiedResult:
        result = UnifiedResult(prompt=prompt)

        # ── Stage 1: PLAN ────────────────────────────────────────────────
        with _tracer.start_as_current_span("agent.plan"):
            plan = await self._plan(prompt)
        result.needs_rag = bool(plan.get("needs_rag"))
        result.rag_query = plan.get("rag_query") or None
        actions = plan.get("actions") or []
        result.planned_actions = actions

        logger.info(
            f"🧭 Unified plan: needs_rag={result.needs_rag}, "
            f"actions={[a.get('action') for a in actions]}"
        )

        # ── Stage 2: RETRIEVE (RAG) ──────────────────────────────────────
        if result.needs_rag:
            # Long-term memory: recall salient facts about this user and inject
            # them into synthesis so answers stay personal across sessions.
            memory_context = None
            if user_id and db is not None:
                try:
                    from app.services.memory_service import MemoryService
                    facts = await MemoryService().recall(db, user_id, result.rag_query or prompt)
                    if facts:
                        memory_context = "Known facts about the user:\n" + "\n".join(
                            f"- {f}" for f in facts
                        )
                except Exception as e:
                    logger.debug(f"Memory recall skipped: {e}")

            with _tracer.start_as_current_span("agent.retrieve"):
                rag = await self.query_service.query(
                    query=result.rag_query or prompt,
                    document_ids=document_ids,
                    top_k=top_k,
                    use_reasoning=use_reasoning,
                    history_context=memory_context,
                )
            result.answer = rag.answer
            result.citations = [c.model_dump() for c in rag.citations] if rag.citations else []
            result.confidence_score = rag.confidence_score
            result.confidence_level = rag.confidence_level
        elif not actions:
            # No documents needed and nothing to do → plain LLM reply.
            gateway = LLMGateway.get_instance()
            result.answer = await gateway.generate(
                prompt=prompt, task_type=TaskType.SYNTHESIZE
            )

        # ── Stage 3: ACT (MCP workflow, confirmation-gated) ──────────────
        if actions:
            steps = self._inject_answer(actions, result.answer)
            orchestrator = MCPOrchestrator()

            # Dry-run: show exactly what WOULD happen, execute nothing.
            if dry_run:
                with _tracer.start_as_current_span("agent.preview"):
                    result.workflow = {
                        "status": "preview",
                        "dry_run": True,
                        "steps": orchestrator.preview_workflow(steps),
                        "pending_confirmation": None,
                    }
                return result

            if not user_id or db is None:
                result.error = (
                    "This request includes an action, which needs a connected "
                    "account. Provide user_id (and run via the API) to execute it."
                )
                return result

            try:
                with _tracer.start_as_current_span("agent.act") as span:
                    span.set_attribute("agent.action_count", len(steps))
                    wf = await orchestrator.execute_workflow(
                        steps=steps, user_id=user_id, db=db, prompt=prompt
                    )
                result.workflow = {
                    "execution_id": wf.execution_id,
                    "status": wf.status,
                    "total_elapsed_ms": round(wf.total_elapsed_ms, 1),
                    "steps": [s.to_dict() for s in wf.steps],
                    "pending_confirmation": (
                        wf.pending_confirmation.to_dict()
                        if wf.pending_confirmation
                        else None
                    ),
                }

                # If the prompt was answered purely by an action (no RAG), the
                # action's RETURNED DATA is the answer the user wants to see
                # (e.g. "list my Drive files"). Synthesize it into result.answer
                # so the UI has something to render — otherwise the reply is blank.
                if not result.answer:
                    tool_results = [
                        {"provider": s.provider, "action": s.action, "data": s.result.data}
                        for s in wf.steps
                        if s.status == "completed"
                        and s.result and s.result.success
                        and s.result.data is not None
                    ]
                    if tool_results:
                        result.answer = await self._synthesize_action_results(prompt, tool_results)
            except Exception as e:
                logger.error(f"Unified workflow failed: {e}")
                result.error = f"Action execution failed: {str(e)[:200]}"

        return result

    # ── Helpers ──────────────────────────────────────────────────────────

    async def _plan(self, prompt: str) -> dict:
        """Ask the LLM to split the prompt into a RAG question + action steps."""
        from app.api.v1.endpoints.mcp import _build_action_catalog

        gateway = LLMGateway.get_instance()
        system = _PLANNER_SYSTEM.format(
            catalog=_build_action_catalog(), answer_token=ANSWER_TOKEN
        )
        try:
            raw = await gateway.generate(
                prompt=f"User: {prompt}",
                system_instruction=system,
                temperature=0.1,
                max_tokens=700,
                task_type=TaskType.SYNTHESIZE,
            )
            return self._parse_json(raw)
        except Exception as e:
            logger.warning(f"Planner failed, treating as pure RAG query: {e}")
            # Safe default: answer from documents, take no action.
            return {"needs_rag": True, "rag_query": prompt, "actions": []}

    @staticmethod
    def _parse_json(text: str) -> dict:
        """Parse planner JSON, tolerating code fences and raw newlines."""
        text = text.strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[-1]
            if text.endswith("```"):
                text = text[:-3]
            text = text.strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            sanitized = (
                text.replace("\r\n", "\\n").replace("\r", "\\n")
                .replace("\n", "\\n").replace("\t", "\\t")
            )
            return json.loads(sanitized)

    async def _synthesize_action_results(self, prompt: str, results: list[dict]) -> str:
        """Turn raw tool output (e.g. a Drive file list) into a readable answer.

        Used when a prompt is satisfied by a read action rather than RAG, so the
        returned data is itself the answer. Mirrors the synthesis step in the
        MCP chat endpoint. Falls back to a plain text listing if the LLM fails.
        """
        data_str = json.dumps(results, indent=2, default=str)
        if len(data_str) > 8000:
            data_str = data_str[:8000] + "\n... (truncated)"

        synthesis_prompt = (
            f'User asked: "{prompt}"\n\n'
            f"Data retrieved from the connected tools:\n{data_str}\n\n"
            f"Write a clear, helpful answer based on this data. Use bullet points "
            f"or a table where it helps. For files, show name, type, and modified "
            f"date. Be concise. Do not mention raw JSON or that this came from a tool."
        )
        try:
            gateway = LLMGateway.get_instance()
            reply = await gateway.generate(
                prompt=synthesis_prompt,
                system_instruction="You format tool results into a concise, readable answer.",
                temperature=0.3,
                max_tokens=1200,
                task_type=TaskType.SYNTHESIZE,
            )
            return reply.strip()
        except Exception as e:
            logger.warning(f"Action-result synthesis failed, using fallback: {e}")
            lines: list[str] = []
            for r in results:
                data = r.get("data")
                if isinstance(data, list):
                    for item in data[:25]:
                        if isinstance(item, dict):
                            name = item.get("name") or item.get("subject") or item.get("title") or item.get("id", "")
                            lines.append(f"- {name}")
                        else:
                            lines.append(f"- {item}")
                elif data is not None:
                    lines.append(f"- {data}")
            return "\n".join(lines) if lines else "The action completed, but returned no data to show."

    @staticmethod
    def _inject_answer(actions: list[dict], answer: str) -> list[dict]:
        """Replace the {{answer}} placeholder in action params with the answer."""
        def fill(value):
            if isinstance(value, str):
                return value.replace(ANSWER_TOKEN, answer)
            if isinstance(value, list):
                return [fill(v) for v in value]
            if isinstance(value, dict):
                return {k: fill(v) for k, v in value.items()}
            return value

        steps = []
        for a in actions:
            steps.append(
                {
                    "provider": a.get("provider", ""),
                    "action": a.get("action", ""),
                    "params": fill(a.get("params", {})),
                }
            )
        return steps
