"""
Agentic Loop Service — an autonomous ReAct-style controller that pursues the
user's goal across multiple think → act → observe iterations, streaming its
reasoning (the "thinking process") as SSE events.

Unlike UnifiedAgentService (a single plan → retrieve → act pass), this keeps
looping: the controller LLM sees every observation — including tool errors — and
chooses the next move (search documents, call a connected tool, finish with an
answer, or give up) until the goal is achieved or proven unreachable.

It re-uses the existing building blocks rather than reimplementing them:
  • QueryService     → document retrieval (RAG)
  • MCPOrchestrator  → connected-tool actions (Gmail / Drive / Docs / Sheets / Slack)
  • LLMGateway       → the controller + final-answer synthesis
"""

import json
import re
from datetime import datetime
from typing import AsyncIterator, Optional

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.gateway import LLMGateway
from app.llm.task_router import TaskType
from app.config.settings import get_settings
from app.services.query_service import QueryService
from app.integrations.mcp.orchestrator import MCPOrchestrator

# How much of each tool/RAG observation the controller is allowed to see. Large
# enough that a full list (e.g. every Drive document) survives, after compaction.
_OBS_LIMIT = 8000


_CONTROLLER_SYSTEM = """You are an autonomous agent that achieves the user's GOAL by reasoning and acting in a loop.

The current date and time is {now}. Treat this as "today" / "now".

Each turn you see the GOAL and the OBSERVATIONS gathered so far. Choose ONE next step.

## Capabilities
1. rag_search — search the user's INDEXED DOCUMENTS for information.
2. tool       — run a connected-tool action (Gmail, Drive, Docs, Sheets, Slack, web).
3. finish     — you can answer the goal now. Provide the complete final answer.
4. clarify    — the request is AMBIGUOUS and you cannot safely proceed. Ask the user a
                short question (optionally with 2–4 options) INSTEAD of guessing.
5. give_up    — the goal genuinely cannot be achieved with the available tools.

## Available tool actions
{catalog}

## Output — RAW JSON ONLY (no markdown, no code fences):
{{
  "thought": "<one or two sentences: what to do next and why>",
  "action": "rag_search | tool | finish | clarify | give_up",
  "rag_query": "<query>",                                       // when action=rag_search
  "tool": {{"provider":"<p>","action":"<a>","params":{{...}}}},    // when action=tool
  "answer": "<the complete final answer for the user>",          // when action=finish
  "question": "<your short clarifying question>",                // when action=clarify
  "options": ["option A", "option B"],                           // optional, with clarify
  "reason": "<why it cannot be done>"                            // when action=give_up
}}

## Rules
- MATCH EFFORT TO DIFFICULTY. If the goal is simple, conversational, or answerable from
  what you already know (INCLUDING the current date above), just FINISH immediately with
  the answer — do NOT search or call any tool. Speed matters for easy questions.
- The CURRENT DATE / TIME / DAY is given at the top. Answer any date/time/day question
  DIRECTLY from it and FINISH. NEVER web_search for the date — web results for "today's
  date" are unreliable and conflicting.
- When you choose "finish", you MUST put the COMPLETE answer in the "answer" field.
- Use tools ONLY when the goal genuinely needs: the user's own documents (rag_search),
  CURRENT/EXTERNAL data (web.web_search then web.fetch_url), or an ACTION (email/Slack/…).
- For info that CHANGES over time or that you're unsure of (news, "latest", prices, live
  events): web.web_search first, then web.fetch_url the best result. Read the sources and
  write the real content — NEVER just hand the user a list of links. Note today's date when
  results look stale, and prefer the most recent ones.
- If the request is genuinely AMBIGUOUS (missing a key detail, several valid meanings),
  use "clarify" to ASK the user — do NOT guess randomly.
- Once you've started gathering, don't finish with an empty or "go check these sites" answer.
- If an action FAILED, read its error and try a DIFFERENT approach. Don't repeat a failing
  call. NEVER invent IDs — discover them with a list/search action first.
- For "to all Slack channels" use slack.broadcast_message; to send a Drive file to Slack use
  slack.send_drive_file with {{"channel","drive_file_name"}}.
- For a tool call, ALWAYS set "action":"tool" with the call in the "tool" object.
- When you finish after gathering, write a COMPLETE answer with specifics and CITE source URLs.

## Be smart (common sense)
- Infer the user's real intent and sensible defaults from context — don't be robotic. Read
  between the lines and do what a thoughtful human assistant would do.
- Prefer the FRESHEST information. If sources look old or disagree, fetch another and trust
  the most recent, clearly-dated one. Never present stale data as if it were current.
- For "deep"/"research"/"accurate"/"latest" requests, gather from SEVERAL independent sources
  and cross-check before answering — do NOT compromise on freshness or accuracy.
- Only "clarify" when genuinely necessary; otherwise make the sensible choice and proceed.
"""


class AgenticLoop:
    """Streams an autonomous reasoning+action loop until the goal is met."""

    def __init__(self, max_iterations: int = 0):
        self.max_iterations = max_iterations or get_settings().agent_max_iterations
        self.query_service = QueryService()

    async def run_stream(
        self,
        prompt: str,
        user_id: str = "",
        document_ids: Optional[list[str]] = None,
        db: Optional[AsyncSession] = None,
        top_k: int = 10,
        history: Optional[list[dict]] = None,
    ) -> AsyncIterator[dict]:
        from app.api.v1.endpoints.mcp import _build_action_catalog

        gateway = LLMGateway.get_instance()
        now = datetime.now().strftime("%A, %B %d, %Y (%Y-%m-%d), %H:%M")
        system = _CONTROLLER_SYSTEM.format(catalog=_build_action_catalog(), now=now)
        convo = self._format_history(history)

        # Deep-think mode: when the user signals they want depth/accuracy/freshness,
        # give the loop more rounds and tell it to use advanced search + cross-check.
        deep = self._is_deep(prompt)
        max_iters = max(self.max_iterations, 18) if deep else self.max_iterations
        if deep:
            convo = (convo + "\n\n" if convo else "") + (
                "NOTE: The user wants DEEP, careful research. Do not rush. Gather from "
                "MULTIPLE independent sources, use web.web_search with search_depth='advanced', "
                "cross-check facts, and prioritise the most RECENT information. Take as many "
                "rounds as you need before finishing.")

        scratchpad: list[str] = []
        final_answer: Optional[str] = None
        achieved = False
        gathered = 0   # count of SUCCESSFUL info-gathering observations
        seen_sigs: set = set()   # executed (provider.action+params) — block repeats
        n = 0

        yield _think("start", "Understanding the goal", prompt, "🎯", "done")
        if deep:
            yield _think("start", "Deep research mode — multiple sources, freshest data", "", "🧠", "done")

        for n in range(1, max_iters + 1):
            yield {"type": "iteration", "data": {"n": n, "max": max_iters}}

            # ── THINK: ask the controller for the next step ──────────────
            decision = await self._decide(gateway, system, prompt, scratchpad, convo)
            thought = (decision.get("thought") or "").strip()
            raw_action = (decision.get("action") or "").strip()
            action = raw_action.lower()
            yield _think("reason", f"Step {n} · deciding next move", thought or "(no reasoning)", "🧠", "done")

            # ── CLARIFY: ask the user instead of guessing ────────────────
            if action == "clarify":
                question = (decision.get("question") or "Could you clarify what you'd like?").strip()
                opts = decision.get("options") or []
                opts = [str(o) for o in opts][:4] if isinstance(opts, list) else []
                yield _think("clarify", "Need a quick clarification", question, "❓", "done")
                yield {"type": "clarify", "data": {"question": question, "options": opts}}
                yield {"type": "answer", "data": question}
                yield {"type": "done", "data": {"iterations": n, "achieved": False, "needs_input": True}}
                return

            # ── FINISH ───────────────────────────────────────────────────
            if action == "finish":
                answer_draft = (decision.get("answer") or "").strip()
                if gathered == 0:
                    # Controller already gave a real answer → use it (FAST path).
                    if len(answer_draft) >= 20:
                        final_answer = answer_draft
                        yield _think("finish", "Answering directly", "", "✅", "done")
                        achieved = True
                        break
                    # It wants to finish but gave NO answer. Disambiguate directly:
                    # answer from knowledge/the current date, or only THEN gather. This
                    # avoids wrongly shoving simple questions (e.g. "today's date") into
                    # a web-search spiral.
                    direct = await self._direct_answer(gateway, prompt, convo, now)
                    if direct and direct.strip().upper() != "NEED_SEARCH":
                        final_answer = direct.strip()
                        yield _think("finish", "Answering directly", "", "✅", "done")
                        achieved = True
                        break
                    if n < max_iters:
                        scratchpad.append(
                            "Observation: This needs LIVE/EXTERNAL info — call web.web_search "
                            "then web.fetch_url, then finish with the actual content."
                        )
                        yield _think("reason", "Gathering live information", "", "🔁", "running")
                        continue
                    final_answer = (direct or "I couldn't gather enough to answer.").strip()
                    achieved = False
                    break
                # If the controller already wrote a substantial answer, use it
                # directly (skip the extra synthesis LLM call). Otherwise stream a
                # rich compose pass grounded in everything gathered.
                if len(answer_draft) >= 500:
                    yield _think("finish", "Goal achieved — finalizing answer", "", "✅", "done")
                    final_answer = answer_draft
                else:
                    yield _think("finish", "Composing the final answer", "", "✅", "done")
                    final_answer = ""
                    async for kind, data in self._stream_answer(
                        gateway, prompt, scratchpad, answer_draft, convo
                    ):
                        if kind == "delta":
                            yield {"type": "answer_delta", "data": data}
                        else:
                            final_answer = data
                achieved = True
                break

            # ── GIVE UP ──────────────────────────────────────────────────
            if action == "give_up":
                final_answer = (decision.get("reason") or
                                "I couldn't achieve this with the tools available.").strip()
                yield _think("give_up", "Cannot achieve the goal", final_answer, "🛑", "failed")
                break

            # ── RAG SEARCH ───────────────────────────────────────────────
            if action == "rag_search":
                q = (decision.get("rag_query") or prompt).strip()
                yield _think("retrieve", "Searching your documents", q, "📚", "running")
                obs = await self._do_rag(q, document_ids, top_k)
                if not obs.startswith("ERROR"):
                    gathered += 1
                yield _think("retrieve", "Document search complete", obs[:400], "📚", "done")
                scratchpad.append(f"Thought: {thought}\nAction: rag_search({q})\nObservation: {obs[:_OBS_LIMIT]}")
                continue

            # ── TOOL ACTION (tolerant: accepts {action:"tool", tool:{…}} OR
            #    the common shorthand action:"provider.action") ─────────────
            provider, act, params = self._extract_tool(decision, raw_action)
            if provider and act:
                # Deep mode → use Tavily 'advanced' depth for richer, fresher results.
                if deep and provider == "web" and act == "web_search" and not params.get("search_depth"):
                    params["search_depth"] = "advanced"
                # Anti-spiral: block an IDENTICAL call we've already run — the result
                # is already in the scratchpad, so re-running just wastes rounds.
                sig = f"{provider}.{act}:{json.dumps(params, sort_keys=True, default=str)}"
                if sig in seen_sigs:
                    scratchpad.append(
                        f"Observation: You ALREADY ran {provider}.{act} with these exact "
                        f"params (result is above). Do NOT repeat it — FINISH using what you "
                        f"have, or take a clearly different action."
                    )
                    yield _think("act", "Skipping repeated action — finalize next", f"{provider}.{act}", "🔁", "done")
                    continue
                seen_sigs.add(sig)
                label = self._action_label(provider, act, params)
                yield {"type": "action", "data": {
                    "provider": provider, "action": act, "params": params,
                    "status": "running", "label": label}}
                ok, obs = await self._do_tool(provider, act, params, user_id, db)
                if ok:
                    gathered += 1
                yield {"type": "action", "data": {
                    "provider": provider, "action": act, "params": params,
                    "status": "completed" if ok else "failed", "summary": obs[:600], "label": label}}
                scratchpad.append(
                    f"Thought: {thought}\n"
                    f"Action: {provider}.{act}({json.dumps(params, default=str)[:300]})\n"
                    f"Observation: {obs[:_OBS_LIMIT]}"
                )
                continue

            # ── UNRECOGNIZED — nudge the controller back onto the contract ─
            scratchpad.append(
                f"Observation: ERROR — could not parse a usable next step from "
                f"action='{raw_action}'. Reply with action 'tool' and a tool "
                f"object {{provider, action, params}}, or 'finish'/'rag_search'."
            )
            yield _think("act", "Re-planning the next step", raw_action or "(empty)", "🔁", "running")

        # ── Exhausted iterations without finishing → synthesize (streamed) ──
        if final_answer is None:
            yield _think("synthesize", "Composing the best answer from everything gathered", "", "🧩", "done")
            final_answer = ""
            async for kind, data in self._stream_answer(gateway, prompt, scratchpad, "", convo):
                if kind == "delta":
                    yield {"type": "answer_delta", "data": data}
                else:
                    final_answer = data
            achieved = gathered > 0

        yield {"type": "answer", "data": final_answer or "I wasn't able to produce an answer."}
        yield {"type": "done", "data": {"iterations": n, "achieved": achieved}}

    # ── internals ────────────────────────────────────────────────────────

    async def _decide(self, gateway, system: str, prompt: str,
                      scratchpad: list[str], convo: str = "") -> dict:
        history = "\n\n".join(scratchpad[-8:]) if scratchpad else "(no actions taken yet)"
        convo_block = f"CONVERSATION SO FAR:\n{convo}\n\n" if convo else ""
        user = (
            f"{convo_block}"
            f"GOAL: {prompt}\n\n"
            f"OBSERVATIONS SO FAR:\n{history}\n\n"
            f"Decide the next step. Respond with RAW JSON only."
        )
        for attempt in range(2):
            try:
                raw = await gateway.generate(
                    prompt=user, system_instruction=system,
                    temperature=0.2, max_tokens=650, task_type=TaskType.FAST,
                )
                return self._parse_json(raw)
            except Exception as e:
                logger.warning(f"Controller decision attempt {attempt + 1} failed: {e}")
        # Both attempts failed. Don't finish empty: if nothing gathered yet, run a
        # web search to make progress; otherwise compose from what we have.
        if not scratchpad:
            return {"thought": "Falling back to a web search to gather information.",
                    "action": "tool",
                    "tool": {"provider": "web", "action": "web_search", "params": {"query": prompt}}}
        return {"thought": "Composing an answer from what I've gathered.",
                "action": "finish", "answer": ""}

    async def _do_rag(self, query: str, document_ids, top_k: int) -> str:
        try:
            rag = await self.query_service.query(
                query=query, document_ids=document_ids, top_k=top_k, use_reasoning=True,
            )
            return rag.answer or "(no relevant content found in the documents)"
        except Exception as e:
            return f"ERROR during document search: {e}"

    async def _do_tool(self, provider: str, action: str, params: dict, user_id: str, db) -> tuple[bool, str]:
        try:
            orchestrator = MCPOrchestrator()
            wf = await orchestrator.execute_workflow(
                steps=[{"provider": provider, "action": action, "params": params}],
                user_id=user_id, db=db, prompt=f"agentic:{provider}.{action}",
            )
            step = wf.steps[0] if wf.steps else None
            if step and step.status == "completed" and step.result and step.result.success:
                return True, json.dumps(self._compact_data(step.result.data), default=str)
            err = (
                (step.error if step else None)
                or (step.result.error if step and step.result else None)
                or "action failed"
            )
            return False, f"ERROR: {err}"
        except Exception as e:
            return False, f"ERROR: {e}"

    async def _direct_answer(self, gateway, prompt: str, convo: str, now: str) -> str:
        """Answer a goal directly from knowledge + the current date, OR return the
        token NEED_SEARCH if it genuinely requires live/external data. Used when the
        controller wants to finish but gave no answer — so we don't wrongly push a
        simple question (e.g. 'today's date') into a web-search loop."""
        convo_block = f"CONVERSATION SO FAR:\n{convo}\n\n" if convo else ""
        system = (
            f"Today is {now}. Answer the user's goal directly and completely from your "
            "own knowledge and the date above; use markdown when helpful.\n"
            "If — and ONLY if — the goal genuinely needs LIVE or VERY RECENT external "
            "information you cannot know (today's news, current prices, live scores, very "
            "recent events), reply with EXACTLY the single token NEED_SEARCH and nothing "
            "else. For the current date / time / day, ALWAYS answer directly — never NEED_SEARCH."
        )
        try:
            reply = await gateway.generate(
                prompt=f"{convo_block}GOAL: {prompt}", system_instruction=system,
                temperature=0.3, max_tokens=800, task_type=TaskType.FAST,
            )
            return (reply or "").strip()
        except Exception as e:
            logger.warning(f"Direct-answer failed: {e}")
            return ""

    def _compose_prompt(self, prompt: str, scratchpad: list[str],
                        draft: str, convo: str) -> tuple[str, str]:
        """Build the (system, user) prompt for the rich final-answer synthesis."""
        history = "\n\n".join(scratchpad[-12:]) if scratchpad else "(no information was gathered)"
        now = datetime.now().strftime("%A, %B %d, %Y")
        convo_block = f"CONVERSATION SO FAR:\n{convo}\n\n" if convo else ""
        system = (
            f"You are a meticulous expert assistant. Today is {now}. Using ONLY the "
            "observations the agent gathered below, write a COMPLETE, richly detailed "
            "answer to the user's goal — the kind of thorough, satisfying reply ChatGPT "
            "or Claude would give.\n"
            "- Open with a one-line direct answer, then expand.\n"
            "- Use markdown: clear headings or bold lead-ins, and bullet points.\n"
            "- Be specific: pull in the concrete facts, names, numbers and dates from "
            "the observations. Summarize the actual CONTENT — never just tell the user "
            "to 'visit these links'.\n"
            "- Mind the date: if the gathered info looks older than today, say so and "
            "lead with the freshest items.\n"
            "- If observations include source URLs, end with a '## Sources' list of "
            "markdown links.\n"
            "- Do NOT invent anything beyond the observations; if something is missing, "
            "note it briefly. Prefer depth and usefulness over brevity."
        )
        user = (f"{convo_block}USER GOAL: {prompt}\n\nGATHERED OBSERVATIONS:\n{history}\n\n"
                f"Existing draft (may be empty): {draft}\n\n"
                f"Write the final, comprehensive answer now.")
        return system, user

    async def _compose_final_answer(self, gateway, prompt: str, scratchpad: list[str],
                                    draft: str, convo: str = "") -> str:
        """Non-streaming final-answer synthesis (used as a fallback)."""
        system, user = self._compose_prompt(prompt, scratchpad, draft, convo)
        try:
            reply = await gateway.generate(
                prompt=user, system_instruction=system,
                temperature=0.4, max_tokens=2200, task_type=TaskType.SYNTHESIZE,
            )
            return reply.strip() or draft or "I gathered information but couldn't compose a full answer."
        except Exception as e:
            logger.warning(f"Final answer composition failed: {e}")
            return draft or "I gathered some information but couldn't finalize a complete answer."

    async def _stream_answer(self, gateway, prompt: str, scratchpad: list[str],
                             draft: str, convo: str = "") -> AsyncIterator[tuple[str, str]]:
        """Stream the final answer token-by-token for ChatGPT-like perceived speed.
        Yields ('delta', chunk) for each chunk, then ('final', full_text). Falls back
        to the non-streaming synthesis if streaming yields nothing."""
        system, user = self._compose_prompt(prompt, scratchpad, draft, convo)
        acc = ""
        try:
            async for chunk in gateway.generate_stream(
                prompt=user, system_instruction=system,
                temperature=0.4, max_tokens=2200, task_type=TaskType.SYNTHESIZE,
            ):
                if chunk:
                    acc += chunk
                    yield ("delta", chunk)
        except Exception as e:
            logger.warning(f"Streaming compose failed ({e}); falling back to non-streaming.")
        if not acc.strip():
            acc = await self._compose_final_answer(gateway, prompt, scratchpad, draft, convo)
        yield ("final", acc.strip())

    # Phrases that signal the user wants a deeper, more careful, fresher answer.
    _DEEP_HINTS = (
        "deep think", "deepthink", "deep research", "deeply", "in depth", "in-depth",
        "thorough", "detailed", "research", "comprehensive", "be accurate", "accurate",
        "double check", "double-check", "cross check", "cross-check", "verify",
        "make sure", "don't compromise", "do not compromise", "most recent",
        "latest", "up to date", "up-to-date", "extensive",
    )

    @classmethod
    def _is_deep(cls, prompt: str) -> bool:
        p = (prompt or "").lower()
        return any(h in p for h in cls._DEEP_HINTS)

    @staticmethod
    def _action_label(provider: str, action: str, params: dict):
        """A human-readable label so the timeline shows WHAT site/query is hit."""
        if provider == "web" and action == "web_search":
            return f"🔎 {params.get('query', '')}".strip()
        if provider == "web" and action == "fetch_url":
            return f"🌐 {params.get('url', '')}".strip()
        return None

    @staticmethod
    def _format_history(history: Optional[list[dict]]) -> str:
        """Render recent conversation turns as 'User: …/Assistant: …' for context."""
        if not history:
            return ""
        lines = []
        for m in history[-6:]:
            role = "User" if m.get("role") == "user" else "Assistant"
            content = (m.get("content") or "").strip()
            if content:
                lines.append(f"{role}: {content[:600]}")
        return "\n".join(lines)

    # Fields that are bulky and useless for the model's reasoning — dropping them
    # lets a LONG list of items (e.g. all Drive files) fit in the observation
    # budget so the agent sees ALL results, not just the first few.
    _DROP_KEYS = {"webViewLink", "webContentLink", "content_base64", "iconLink",
                  "thumbnailLink", "parents", "permissions", "exportLinks"}

    @classmethod
    def _compact_data(cls, data):
        """Shrink tool output: keep human-meaningful fields, drop bulky/long ones."""
        def shrink(item):
            if isinstance(item, dict):
                return {k: v for k, v in item.items()
                        if k not in cls._DROP_KEYS
                        and not (isinstance(v, str) and len(v) > 300)}
            return item
        if isinstance(data, list):
            return [shrink(x) for x in data]
        if isinstance(data, dict):
            return shrink(data)
        return data

    @staticmethod
    def _extract_tool(decision: dict, raw_action: str) -> tuple[str, str, dict]:
        """Normalize a controller decision into (provider, action, params).

        Tolerates both the strict {action:"tool", tool:{provider,action,params}}
        shape and the very common shorthand where the model puts the tool name
        straight in the action field, e.g. action:"slack.send_message". Without
        this, valid steps were rejected as 'Unknown'."""
        tool = decision.get("tool") if isinstance(decision.get("tool"), dict) else {}
        params = tool.get("params") or tool.get("input") \
            or decision.get("params") or decision.get("input") or {}
        if not isinstance(params, dict):
            params = {}

        provider = str(tool.get("provider") or "").strip()
        action_name = str(tool.get("action") or "").strip()

        # Shorthand "provider.action" placed in the action field.
        if (not provider or not action_name) and "." in raw_action:
            head, _, tail = raw_action.partition(".")
            if head.lower() not in ("finish", "give_up", "rag_search"):
                provider = provider or head.strip()
                action_name = action_name or tail.strip()

        # If the model repeated the provider inside the action ("slack.send…").
        if provider and action_name.startswith(provider + "."):
            action_name = action_name[len(provider) + 1:]

        return provider, action_name, params

    @staticmethod
    def _parse_json(text: str) -> dict:
        text = (text or "").strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[-1]
            if text.endswith("```"):
                text = text[:-3]
            text = text.strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", text, re.DOTALL)
            if match:
                return json.loads(match.group(0))
            raise


def _think(phase: str, title: str, detail: str, icon: str, status: str) -> dict:
    """Build a 'thinking' SSE event for the live reasoning timeline."""
    return {"type": "thinking", "data": {
        "phase": phase, "title": title, "detail": detail, "icon": icon, "status": status}}
