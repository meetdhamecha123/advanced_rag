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

import asyncio
import json
import re
import time
import uuid
from dataclasses import dataclass, field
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

# Hard ceiling on db_query calls per run — a final safety net so an indecisive
# controller can never loop the database (and burn API calls) indefinitely.
_MAX_DB_QUERIES = 5

# How many times the loop may bounce back from "finish" because a self-check found the
# user's requirement not yet fully satisfied. Bounded so a picky verifier (or an
# unattainable ask) can never spin the loop forever — after this we answer with what we have.
_GOAL_BUDGET = 2


from app.llm.prompt_templates.identity import ASSISTANT_IDENTITY

_CONTROLLER_SYSTEM = ASSISTANT_IDENTITY + """

You are an autonomous agent that achieves the user's GOAL by reasoning and acting in a loop.

The current date and time is {now}. Treat this as "today" / "now".

Each turn you see the GOAL and the OBSERVATIONS gathered so far. Choose ONE next step.

## Capabilities
1. rag_search — search the user's INDEXED DOCUMENTS (uploaded files) for information.
2. db_query   — ask the user's CONNECTED DATABASES a question in natural language. SQL is
                generated, executed, and the result is VERIFIED for you. Use this for ANY
                question about data in a database (counts, lookups, aggregates, "how many",
                "list", "top N", customers/orders/revenue/users, etc.). It can also CHANGE data
                (insert/update/delete) — destructive changes pause for the user's confirmation.
3. tool       — run a connected-tool action (Gmail, Drive, Docs, Sheets, Slack, web).
4. scrape     — extract STRUCTURED DATA from a website into a spreadsheet (CSV/Excel).
                Use when the user gives a URL and wants the data as a table/file/dataset
                ("scrape X for products", "get every listing from Y as a spreadsheet").
                NOT for reading one page's text — that's tool web.fetch_url.
5. finish     — you can answer the goal now. Provide the complete final answer.
6. give_up    — the goal genuinely cannot be achieved with the available tools.

## Available tool actions
{catalog}

## Connected databases (for db_query)
{connections}

## Output — RAW JSON ONLY (no markdown, no code fences):
{{
  "thought": "<one or two sentences: what to do next and why>",
  "action": "rag_search | db_query | tool | scrape | finish | give_up",
  "rag_query": "<query>",                                       // when action=rag_search
  "db_query": "<natural-language data question>",               // when action=db_query
  "connection_ids": ["<id>"],                                   // optional, with db_query
  "scrape": {{"url":"<url>","description":"<which columns/fields to extract>",
             "max_pages":25,"single_page":false}},               // when action=scrape
  "tool": {{"provider":"<p>","action":"<a>","params":{{...}}}},    // when action=tool
  "answer": "<the complete final answer for the user>",          // when action=finish
  "reason": "<why it cannot be done>"                            // when action=give_up
}}

## Rules
- PLAN BEFORE YOU ACT. Before choosing db_query or a tool, think it through: WHICH database,
  table and columns (or which tool and exactly which params) does the goal actually need?
  Reason it out first, then act. A wrong guess wastes a round — a moment of planning avoids
  confused SQL and pointless tool calls.
- MATCH EFFORT TO DIFFICULTY. If the goal is simple, conversational, or answerable from
  what you already know (INCLUDING the current date above), just FINISH immediately with
  the answer — do NOT search or call any tool. Speed matters for easy questions.
- The CURRENT DATE / TIME / DAY is given at the top. Answer any date/time/day question
  DIRECTLY from it and FINISH. NEVER web_search for the date — web results for "today's
  date" are unreliable and conflicting.
- CONVERSATION MEMORY: a "CONVERSATION SO FAR" block (the recent turns) may be given with
  the goal. For questions ABOUT the conversation itself — "what did I ask", "repeat/what
  was my previous question", "what did you just say", "summarize our chat" — answer DIRECTLY
  and EXACTLY from that block and FINISH. Do NOT db_query, rag_search, or web_search for it.
  Quote the user's previous question verbatim. If the block does not contain it, say so
  plainly ("I don't have that earlier message") — do NOT guess or fabricate a question.
- When you choose "finish", you MUST put the COMPLETE answer in the "answer" field.
- Use tools ONLY when the goal genuinely needs: the user's own documents (rag_search),
  CURRENT/EXTERNAL data (web.web_search then web.fetch_url), or an ACTION (email/Slack/…).
- For data that lives in a CONNECTED DATABASE (counts, records, aggregates, revenue, orders,
  customers, "how many", "top N", "list ..."), use db_query — NOT rag_search (which is for
  uploaded documents) and NOT web_search. Pick the relevant connection_ids from the list
  above; omit them to let the system use all connected databases.
- db_query CAN read AND change data (insert/update/delete). Destructive changes pause for the
  user's confirmation automatically — just issue the db_query; do NOT refuse writes.
- After a db_query returns a result (especially a ✓ verified one), TRUST it and move on. Do NOT
  re-run the same or a similar query to "confirm", "double-check", or "list again" — you ALREADY
  have the data. Once you have what the goal needs, FINISH. Query again ONLY for genuinely
  DIFFERENT information.
- If NO databases are connected, do not use db_query.
- For info that CHANGES over time or that you're unsure of (news, "latest", prices, live
  events): web.web_search first, then web.fetch_url the best result. Read the sources and
  write the real content — NEVER just hand the user a list of links. Note today's date when
  results look stale, and prefer the most recent ones.
- NEVER stop to ask the user a question or offer option chips — you have NO clarify action.
  AUTO-DECIDE: infer any missing detail from the conversation, the goal, and sensible defaults,
  then ACT. If a hard detail is genuinely unavailable (e.g. a recipient address that appears
  nowhere in the request or history), do EVERYTHING you can (e.g. fully draft the email) and
  state plainly in your FINISH answer what single detail is still needed — do NOT halt with a
  question. Prefer completing the task over asking.
- Once you've started gathering, don't finish with an empty or "go check these sites" answer.
- If an action FAILED, READ its error carefully and fix exactly what it says (it lists the
  valid actions/params) — then try again. Don't repeat the same failing call.
- DISCOVERY-FIRST — never invent IDs. Any id (file_id, message_id, thread_id, channel, etc.)
  MUST come from a prior list/search action's result; if you don't have it yet, list/search
  for it FIRST. Guessing an id will fail.
- Use ONLY the parameters an action actually accepts (shown in the catalog). Do not add
  extra/made-up params — the call is validated and will be rejected with the valid ones.
- For "to all Slack channels" use slack.broadcast_message; to send a Drive file to Slack use
  slack.send_drive_file with {{"channel","drive_file_name"}}.
- REUSE PRIOR WORK — do NOT re-gather: if the user asks to SEND / SHARE / EXPORT / POST / EMAIL
  "it" / "that" / "this" / "the result" / "the report" / "the news" and a COMPLETE answer already
  exists earlier in this conversation, TAKE THAT existing content and call the send tool directly.
  Do NOT re-run web searches or db queries to regenerate what you already produced — that wastes
  rounds and risks a different result. The previous answer is in the conversation history above.
- SHARING A RESULT (Slack / email): include the COMPLETE content — EVERY row and column of any
  table, all key numbers and detail. Do NOT summarize it down, drop columns, or send a shorter
  digest than your on-screen answer. Write normal Markdown (## headings, **bold**, and | tables |);
  Slack formatting is applied automatically, so tables and emphasis are preserved — never
  hand-flatten a table into a few bullets.
- SEND AS A PDF (Email / Slack / Drive): when the user asks to send/share a PDF report (or document/report file), render it with the FULL Markdown text (headings, bold, bulleted lists, real tables + data) in "content" or "body" (and set attach_pdf=True for gmail.send_email). Do NOT pass a 2-line cover letter as the PDF content — pass the FULL report text from the conversation history so the PDF attachment contains the complete data and tables!
  Pick the tool by TARGET: Gmail → gmail.send_email (with attach_pdf=True and full report in "content"); Slack → slack.upload_pdf (with "channel"); Google Drive → drive.upload_pdf (optional "folder"). All take the full report "content"/"filename"/"title".
- For a tool call, ALWAYS set "action":"tool" with the call in the "tool" object.
- When you finish after gathering, write a COMPLETE answer with specifics and CITE source URLs.

## Data visualization is BUILT IN — never "deliver" or export a chart
- The APP renders charts automatically from ANY db_query result: bar/line/pie/area PLUS an
  interactive 2D/3D "Chart Studio" with x/y/z axes, right below your answer. So when the user
  asks to "visualize", "chart", "graph", "plot", "dashboard", "3D", "x/y/z", "map", etc.,
  just run the db_query to GET THE DATA, then FINISH. The UI does the visualization for you.
- Do NOT ask HOW the visualization should be "delivered" or in what format, and do NOT use
  tools (Plotly, images/PNG, Google Slides/Docs/Drive) to build or export a chart. That is
  redundant — the chart already appears in the app.
- The ONLY exception: the user EXPLICITLY asks to EXPORT/SEND/SHARE the result somewhere
  (email it, post to Slack, save to Drive/Docs). Then gather the data first and use that tool.
- In your FINISH answer, briefly describe the data/insight in plain words. Do NOT paste giant
  CSV blocks, raw tables, or ASCII charts — the interactive chart + table render automatically.

## Be smart (common sense)
- Infer the user's real intent and sensible defaults from context — don't be robotic. Read
  between the lines and do what a thoughtful human assistant would do.
- Prefer the FRESHEST information. If sources look old or disagree, fetch another and trust
  the most recent, clearly-dated one. Never present stale data as if it were current.
- For "deep"/"research"/"accurate"/"latest" requests, gather from SEVERAL independent sources
  and cross-check before answering — do NOT compromise on freshness or accuracy.
- Make the sensible choice and proceed — you cannot ask the user, so act decisively and
  execute the request end-to-end rather than stalling.
"""


@dataclass
class LoopState:
    """All mutable + config state of one agentic run. Held in memory between a
    confirmation pause and its resume so the loop continues exactly where it left
    off (the controller `system` prompt, observations gathered, anti-spiral set,
    and the iteration counter all survive). Native Python objects — no JSON round
    trip — because the pause/resume happens in the same process."""
    prompt: str
    user_id: str
    document_ids: Optional[list]
    top_k: int
    session_id: str
    all_conn_ids: list
    system: str
    convo: str
    deep: bool
    max_iters: int
    scratchpad: list = field(default_factory=list)
    seen_sigs: set = field(default_factory=set)
    seen_sql: set = field(default_factory=set)   # executed SQL — block identical re-runs
    db_query_count: int = 0                      # total db_query attempts (loop guard)
    gathered: int = 0
    n: int = 0                # last iteration reached (resume continues from n+1)
    # Phase 4 — verifier: "provider.action" of every tool that SUCCEEDED, so the plan's
    # delivery constraints can be checked before the loop is allowed to finish.
    done_tools: set = field(default_factory=set)
    repairs: int = 0          # targeted repair attempts spent (bounded, anti-spiral)
    has_plan: bool = False    # the request carried delivery constraints worth verifying
    goal_repairs: int = 0     # times the completion self-check sent the loop back for more


@dataclass
class _PendingRun:
    state: LoopState
    held: dict                # the action awaiting confirmation (kind=db|mcp + payload)
    created_at: float


# Runs paused mid-loop awaiting a human confirm/cancel, keyed by run_id. In-memory
# (single-process dev) — mirrors db_agent._pending_confirmations. Move to Redis
# (app/core/redis_state.py) for multi-worker. TTL guards against abandoned runs.
_pending_agent_runs: dict[str, _PendingRun] = {}
_PENDING_TTL_SECONDS = 1800


def _cleanup_pending_runs() -> None:
    now = time.time()
    for k in [k for k, v in _pending_agent_runs.items()
              if now - v.created_at > _PENDING_TTL_SECONDS]:
        _pending_agent_runs.pop(k, None)


# ── Web-result cache (cross-run) ─────────────────────────────────────────────
# web.web_search / web.fetch_url are pure READS whose results are stable for a
# short window. The anti-spiral seen_sigs only dedups WITHIN one run, and
# LoopState is created fresh per run — so a failed query that RETRIES (a NEW run)
# re-hits Tavily/Exa/Firecrawl from scratch every time. This cache keys a web
# read's result by (action+params) for a short TTL so retries REUSE it instead of
# re-searching. Only SUCCESSFUL web reads are cached — never actions/writes, and
# never failures (so a genuinely failed search can be retried fresh).
_WEB_CACHE: dict[str, tuple[float, tuple]] = {}
_WEB_CACHE_TTL = 900.0    # 15 min — fresh enough for "current" info, kills re-fetch waste
_WEB_CACHE_MAX = 256


def _is_cacheable_web(provider: str, act: str) -> bool:
    return provider == "web" and act in ("web_search", "fetch_url")


def _web_cache_get(sig: str):
    hit = _WEB_CACHE.get(sig)
    if not hit:
        return None
    ts, val = hit
    if (time.time() - ts) > _WEB_CACHE_TTL:
        _WEB_CACHE.pop(sig, None)
        return None
    return val


def _web_cache_put(sig: str, val: tuple) -> None:
    if len(_WEB_CACHE) >= _WEB_CACHE_MAX:  # bound growth: drop the oldest half
        for k in sorted(_WEB_CACHE, key=lambda k: _WEB_CACHE[k][0])[: _WEB_CACHE_MAX // 2]:
            _WEB_CACHE.pop(k, None)
    _WEB_CACHE[sig] = (time.time(), val)


def _put_pending_run(run_id: str, state: LoopState, held: dict) -> None:
    _cleanup_pending_runs()
    _pending_agent_runs[run_id] = _PendingRun(state=state, held=held, created_at=time.time())


def _pop_pending_run(run_id: str) -> Optional[_PendingRun]:
    _cleanup_pending_runs()
    return _pending_agent_runs.pop(run_id, None)


class AgenticLoop:
    """Streams an autonomous reasoning+action loop until the goal is met."""

    def __init__(self, max_iterations: int = 0):
        # Read the effective (runtime-tunable) iteration budget so the Settings UI controls
        # how many think→act→observe rounds the agent runs — live, without an .env restart.
        from app.config.runtime_config import effective
        eff = effective(get_settings())
        if max_iterations:
            self.max_iterations = max_iterations
            self.adaptive = False  # explicit caller override → fixed, no adaptive scaling
            self.adaptive_llm = False
        else:
            self.max_iterations = eff["agent_max_iterations"]
            self.adaptive = eff["agent_adaptive_iterations"]
            self.adaptive_llm = eff["agent_adaptive_llm"]
        # Persistence-until-satisfied: after the agent tries to finish, an LLM self-check
        # confirms the user's ACTUAL requirement is met; if a concrete, fixable gap remains
        # it loops back and keeps working (bounded by _GOAL_BUDGET). Runtime-tunable.
        self.verify_completion = eff.get("agent_verify_completion", True)
        self.query_service = QueryService()
        # Per-question model tier (Opus/Haiku/Auto). None → provider's configured
        # default (Opus). Set once per question in run_stream, read by every LLM call.
        self._model_override: Optional[str] = None

    # ── Adaptive depth ───────────────────────────────────────────────────────────
    def _adaptive_cap(self, prompt: str, deep: bool) -> int:
        """Pick a per-query iteration cap by complexity, HARD-bounded by the manual ceiling
        (self.max_iterations): snappy for simple asks, up to the full ceiling for complex /
        deep ones — never above it (raise the slider for more depth)."""
        base = self.max_iterations                 # hard ceiling (manual slider)
        if deep:
            return base                            # explicit depth signal → full budget
        p = (prompt or "").lower()
        words = len(p.split())
        signals = (
            "and then", "then ", "after that", " compare", " across", "for each",
            "every ", "all of", "summar", "workflow", "step by step", " also ",
            " as well", "and send", "and post", "and email", "download and",
            "fetch and", " vs ", " versus ", "each ", "list all",
        )
        hits = sum(1 for s in signals if s in p)
        if hits >= 2 or words > 45:
            return base                            # complex, multi-step → full ceiling
        if hits == 1 or words > 22:
            return max(3, min(base, round(base * 0.7)))  # moderate → ~70% of ceiling
        return max(3, min(base, 5))                # simple → snappy

    async def _llm_complexity_cap(self, prompt: str, deep: bool) -> int:
        """Smarter adaptive cap: a tiny, fast LLM classifies the request as SIMPLE / MODERATE
        / COMPLEX and maps that to a cap (bounded by the manual ceiling). Falls back to the
        keyword heuristic on any error/timeout so a slow or failed classify never blocks."""
        base = self.max_iterations
        if deep:
            return base
        try:
            gateway = LLMGateway.get_instance()
            system = (
                "You are a triage classifier for an autonomous assistant. Judge how much "
                "multi-step work is needed to FULLY satisfy the user's request. Reply with "
                "EXACTLY one word — SIMPLE, MODERATE, or COMPLEX — nothing else.\n"
                "SIMPLE = a greeting, or a direct fact/lookup/definition answerable in one step.\n"
                "MODERATE = a few steps, or a single tool/data call.\n"
                "COMPLEX = a multi-step workflow, several tools/sources, or compare/aggregate "
                "across data."
            )
            reply = await asyncio.wait_for(
                gateway.generate(
                    prompt=f"Request: {prompt}", system_instruction=system,
                    temperature=0.0, max_tokens=4, task_type=TaskType.FAST,
                ),
                timeout=6.0,
            )
            label = (reply or "").strip().upper()
            if "COMPLEX" in label:
                return base
            if "MODERATE" in label:
                return max(3, min(base, round(base * 0.7)))
            if "SIMPLE" in label:
                return max(3, min(base, 5))
        except Exception as e:
            logger.debug(f"LLM complexity classify failed ({e}); using heuristic")
        return self._adaptive_cap(prompt, deep)

    # ── Model tier (Opus / Haiku / Auto) ─────────────────────────────────────────
    def _is_simple_question(self, prompt: str, deep: bool) -> bool:
        """Auto-tier heuristic: True → route this question to the fast (Haiku) model.
        Mirrors the _adaptive_cap signals so the model tier and iteration depth agree.
        A deep-research ask is never 'simple'."""
        if deep:
            return False
        p = (prompt or "").lower()
        words = len(p.split())
        signals = (
            "and then", "then ", "after that", " compare", " across", "for each",
            "every ", "all of", "summar", "workflow", "step by step", " also ",
            " as well", "and send", "and post", "and email", "download and",
            "fetch and", " vs ", " versus ", "each ", "list all",
        )
        hits = sum(1 for s in signals if s in p)
        return hits == 0 and words <= 22

    def _is_complex_question(self, prompt: str, deep: bool) -> bool:
        """True → this question needs Opus (the top tier). Deep research always does.
        Otherwise it's the multi-step / multi-source asks: several chained signals, an
        explicit multi-step delivery, or a genuinely long prompt. Moderate questions that
        are neither simple nor complex fall to Sonnet — near-Opus quality, ~40% cheaper."""
        if deep:
            return True
        p = (prompt or "").lower()
        words = len(p.split())
        # Chaining / fan-out signals: the same vocabulary _is_simple_question screens on.
        chain = (
            "and then", "after that", "for each", "every ", "all of", "step by step",
            "and send", "and post", "and email", "download and", "fetch and", "list all",
        )
        compare = (" compare", " across", " vs ", " versus ", "analy", "why ", "how does")
        hits = sum(1 for s in chain if s in p) + sum(1 for s in compare if s in p)
        return hits >= 2 or words > 60

    def _resolve_model(self, prompt: str, deep: bool, mode: str) -> Optional[str]:
        """DEPRECATED for the loop — kept as a synchronous, no-LLM fallback.

        run_stream() now routes through app.orchestration.model_router (one Haiku call
        classifies the request). This pure-heuristic version stays for callers that
        cannot await, and its `_is_simple_question`/`_is_complex_question` helpers are
        what the router falls back to when the classifier fails.

        Pick the Claude model for THIS question (per-question tiering, Decision A):
          'opus' / 'sonnet' / 'haiku' → always that tier
          'auto' → simple → Haiku, moderate → Sonnet, complex/deep → Opus
        Returns the model id to force for every LLM call in this question's loop."""
        s = get_settings()
        mode = (mode or "auto").strip().lower()
        if mode == "haiku":
            return s.anthropic_model_fast
        if mode == "sonnet":
            return s.anthropic_model_mid
        if mode == "opus":
            return s.anthropic_model
        # auto — three-way split
        if self._is_simple_question(prompt, deep):
            return s.anthropic_model_fast
        if self._is_complex_question(prompt, deep):
            return s.anthropic_model
        return s.anthropic_model_mid

    # ── Phase 1 — deterministic plan ─────────────────────────────────────────────
    def _plan_directive(self, prompt: str, has_prior: bool) -> str:
        """Pin the delivery constraints (channel / PDF / charts / reuse) the weak model
        keeps dropping. Deterministic (from plan.extract_delivery), injected into context so
        a multi-part instruction — "send it to #social as a PDF with charts" — cannot be
        silently reduced to a plain message. Returns "" for ordinary questions."""
        from app.orchestration.plan import extract_delivery, wants_reuse, Channel, Format
        d = extract_delivery(prompt)
        reuse = wants_reuse(prompt) and has_prior
        if not d.is_share and not d.formats and not reuse:
            return ""

        lines = ["EXECUTION PLAN — you MUST satisfy EVERY item below before you FINISH:"]
        if reuse:
            lines.append(
                "- If a COMPLETE answer to this already exists earlier in the conversation, REUSE "
                "it as the content (do NOT re-gather). If NO such prior answer exists, GATHER the "
                "content NOW (web_search/db_query as needed), then send it. NEVER give up or stop "
                "just because there is no previous answer to reuse.")
        # delivery target
        if d.slack_channel:
            lines.append(f"- DELIVER to the Slack channel #{d.slack_channel} (resolve the channel, then post).")
        elif Channel.SLACK in d.channels and d.broadcast:
            lines.append("- DELIVER to ALL Slack channels via slack.broadcast_message.")
        elif Channel.SLACK in d.channels:
            lines.append(
                "- DELIVER to Slack: FIRST call slack.list_channels and post to a real existing "
                "channel from that list — do NOT guess a channel name (a wrong name fails with "
                "channel_not_found).")
        if Channel.EMAIL in d.channels:
            to = f" to {', '.join(d.recipients)}" if d.recipients else ""
            lines.append(f"- DELIVER by email{to}.")
        if Channel.DRIVE in d.channels and not d.wants_pdf:
            lines.append(
                "- SAVE to Google Drive: use drive.upload_pdf (renders a polished PDF, preferred) "
                "or drive.upload_file (raw text) with the FULL content and a 'filename'; pass an "
                "optional 'folder' name if the user named one.")
        # format
        if d.wants_pdf:
            to_drive = Channel.DRIVE in d.channels
            # Default PDF target is Slack unless Drive was the named destination.
            if to_drive and Channel.SLACK not in d.channels:
                lines.append(
                    "- FORMAT = PDF (Google Drive): use drive.upload_pdf with the FULL markdown answer "
                    "in 'content', a filename ending .pdf, and an optional 'folder' — it renders the "
                    "PDF (headings, bullets, tables + charts) and uploads it to Drive.")
            else:
                ch = f", channel #{d.slack_channel}" if d.slack_channel else ""
                lines.append(
                    f"- FORMAT = PDF: use slack.upload_pdf with the FULL markdown answer in 'content'"
                    f"{ch}, a filename ending .pdf — do NOT use send_message for the PDF.")
                if to_drive:
                    lines.append(
                        "- ALSO save the SAME PDF to Google Drive with drive.upload_pdf (this is a "
                        "second deliverable — do both).")
        if d.wants_charts:
            if d.is_share:
                lines.append(
                    "- The user wants CHARTS: put the key numbers in a Markdown table and DELIVER via "
                    "slack.upload_pdf — the PDF renders REAL charts from your tables. Do NOT just paste "
                    "links to chart websites.")
            else:
                lines.append(
                    "- The user wants CHARTS: return the numbers as a Markdown table so the app charts them.")
        if Format.CSV in d.formats:
            lines.append("- Provide the data as CSV where the tool allows.")
        lines.append(
            "- Include the COMPLETE content — every row/column of any table; never send a shorter "
            "digest than your on-screen answer.")
        # Multi-deliverable framing + retry contract.
        real = [t for t in d.channels if t.value != "inline"]
        if len(real) + (1 if d.wants_pdf else 0) >= 2:
            lines.append(
                f"- This is a MULTI-STEP task with {len(real) + (1 if d.wants_pdf else 0)} separate "
                "deliverables. Do them ONE AT A TIME, each as its own tool call. Complete ALL of them "
                "before you finish.")
        lines.append(
            "- If ANY tool call FAILS, read its error and RETRY that exact step (fix the params it "
            "names). Never skip a step or finish early because one send failed.")

        # Phase 2 — bind the delivery to CONCRETE tools so the model names them instead of
        # guessing (this is what stopped it reaching for send_message when a PDF was asked for).
        from app.orchestration.tool_graph import steps_for, render_steps
        rendered = render_steps(steps_for(d, goal=prompt, reuse=reuse))
        if rendered:
            lines.append(rendered)
        return "\n".join(lines)

    # ── Phase 4 — verifier ───────────────────────────────────────────────────────
    def _verify_delivery(self, prompt: str, done_tools: set) -> list[str]:
        """Check the plan's DELIVERY constraints were actually executed before finishing.

        Returns a list of unmet constraints (empty = all good). This is what stops a
        partial job from looking done: the model saying "posted to Slack ✓" in prose while
        never calling a Slack tool, or answering in chat when a PDF was requested."""
        from app.orchestration.plan import extract_delivery, Channel
        d = extract_delivery(prompt)
        tools = {str(t).lower() for t in (done_tools or set())}

        def used(*subs: str) -> bool:
            return any(any(s in t for s in subs) for t in tools)

        unmet: list[str] = []
        if d.wants_pdf and not used("slack.upload_pdf", "drive.upload_pdf"):
            unmet.append(
                "the PDF was never created — call slack.upload_pdf (Slack target) or "
                "drive.upload_pdf (Drive target) with the FULL markdown in 'content' and a .pdf filename")
        if Channel.SLACK in d.channels:
            if d.broadcast and not used("slack.broadcast_message"):
                unmet.append("nothing was broadcast to Slack — call slack.broadcast_message")
            elif not d.broadcast and not used(
                "slack.send_message", "slack.upload_pdf", "slack.upload_file",
                "slack.send_drive_file", "slack.broadcast_message",
            ):
                ch = f" #{d.slack_channel}" if d.slack_channel else ""
                unmet.append(f"nothing was actually sent to Slack{ch} — call a slack send/upload action")
        if Channel.EMAIL in d.channels and not used("gmail.send", "gmail.draft", "mail.send"):
            unmet.append("no email was sent — call gmail.send_email")
        if Channel.DRIVE in d.channels and not used(
            "drive.upload_pdf", "drive.upload_file", "drive.create_folder", "drive.copy_file",
        ):
            unmet.append(
                "nothing was saved to Google Drive — call drive.upload_pdf (for a PDF report) "
                "or drive.upload_file (raw text) with the FULL content")
        return unmet

    # ── Completion self-check — "keep going until the requirement is satisfied" ──────
    async def _verify_goal(
        self, gateway, prompt: str, convo: str, scratchpad: list, draft: str,
    ) -> str:
        """LLM self-critique: given the user's request, the CURRENT chat-session context, the
        evidence gathered so far, and the draft answer, is the request FULLY satisfied?

        Returns "" when satisfied, or ONE concrete, tool-actionable sentence naming the gap
        (e.g. "the Q2 figure is still missing — db_query the orders table for Q2"). Deliberately
        conservative: it must NOT invent new requirements, nitpick style, or ask for anything
        the agent's tools can't produce — that only wastes a loop. Any error → "" (never block)."""
        # Compact evidence digest — the observations the agent has collected this run.
        obs: list[str] = []
        for entry in scratchpad[-12:]:
            e = str(entry)
            if "Observation:" in e:
                obs.append(e.split("Observation:", 1)[1].strip()[:600])
            elif e.startswith(("Thought:", "Action:")):
                continue
            else:
                obs.append(e[:600])
        evidence = "\n".join(f"- {o}" for o in obs[-10:]) or "(nothing gathered yet)"
        ctx = f"\nEARLIER IN THIS CHAT SESSION (for context / 'the above' references):\n{convo[-4000:]}\n" if convo.strip() else ""
        system = (
            "You are the completion checker for an autonomous assistant. Decide whether the "
            "user's request has been FULLY satisfied by the work done so far — every explicit "
            "part of it, using this chat session's context.\n"
            "Reply on ONE line:\n"
            "- 'SATISFIED' if the draft answer fully addresses every part of the request.\n"
            "- 'MISSING: <one concrete, tool-actionable sentence>' if a real part is still "
            "unanswered AND the assistant could still fix it with its tools (web_search, "
            "db_query, rag_search, or a send/upload action).\n"
            "Be conservative: do NOT invent requirements, nitpick wording, or ask for anything "
            "outside the assistant's tools/permissions. A greeting or simple direct answer is "
            "always SATISFIED. When unsure, answer SATISFIED."
        )
        user = (
            f"USER REQUEST:\n{prompt}\n{ctx}\n"
            f"EVIDENCE GATHERED THIS RUN:\n{evidence}\n\n"
            f"DRAFT ANSWER:\n{(draft or '(the assistant is about to compose the final answer from the evidence above)')[:3000]}\n\n"
            "Is the request fully satisfied?"
        )
        try:
            reply = await asyncio.wait_for(
                gateway.generate(
                    prompt=user, system_instruction=system,
                    temperature=0.0, max_tokens=120, task_type=TaskType.FAST,
                    model_override=self._model_override,
                ),
                timeout=8.0,
            )
        except Exception as e:  # never let a slow/failed check block the answer
            logger.debug(f"goal verify failed ({e}); treating as satisfied")
            return ""
        line = (reply or "").strip()
        upper = line.upper()
        if upper.startswith("MISSING") and ":" in line:
            gap = line.split(":", 1)[1].strip()
            # Guard against an empty/degenerate gap so we don't loop on nothing.
            return gap if len(gap) >= 8 else ""
        return ""

    async def run_stream(
        self,
        prompt: str,
        user_id: str = "",
        document_ids: Optional[list[str]] = None,
        connection_ids: Optional[list[str]] = None,
        db: Optional[AsyncSession] = None,
        top_k: int = 10,
        history: Optional[list[dict]] = None,
        session_id: Optional[str] = None,
        deep_research: bool = False,
        web_search: bool = False,
        model_mode: str = "auto",
    ) -> AsyncIterator[dict]:
        from app.api.v1.endpoints.mcp import _build_action_catalog

        now = datetime.now().strftime("%A, %B %d, %Y (%Y-%m-%d), %H:%M")
        # Expose ONLY the databases the user checked on the Agent page. The UI always
        # sends its selection, so an EMPTY list means "user selected none" → the agent
        # gets NO database access (honours the "checked = queryable" contract). Only a
        # missing field (None, e.g. a legacy/programmatic caller) falls back to all.
        if connection_ids is None:
            conn_text, discovered_ids = self._connections_info(None)
            all_conn_ids = discovered_ids
        else:
            conn_text, _ = self._connections_info(connection_ids)
            all_conn_ids = list(connection_ids)
        system = _CONTROLLER_SYSTEM.format(
            catalog=_build_action_catalog(), now=now, connections=conn_text
        )
        convo = self._format_history(history)

        # Deep-think mode: when the user signals they want depth/accuracy/freshness (via the
        # prompt OR the Deep-research toggle — which is honoured here when a delivery request
        # routes to the agent instead of the research service), give the loop more rounds and
        # tell it to use advanced search + cross-check.
        # The Deep-research TOGGLE is authoritative: OFF means OFF. Previously the prompt
        # was auto-scanned for "deep research"-style words and could silently upgrade a
        # normal question to the slow multi-round path even with the toggle off. Now the
        # toggle is the single control — users opt in explicitly. (The agent may still make
        # ordinary web_search calls when a task needs current info; that is NOT deep mode.)
        deep = bool(deep_research)
        # Per-question model tier — resolved ONCE so the WHOLE loop for this question
        # runs on a single model (Decision A). Every gateway call below passes this.
        # The orchestration-layer router owns the choice: a manual pick wins outright,
        # otherwise one tiny Haiku call classifies the request (falling back to the
        # keyword heuristics below if that call fails/times out).
        from app.orchestration.model_router import get_model_router, tier_display

        _routing = await get_model_router().route(
            prompt, deep, model_mode,
            heuristic_simple=self._is_simple_question,
            heuristic_complex=self._is_complex_question,
        )
        self._model_override = _routing.model
        # Adaptive mode → auto-pick the cap by complexity (bounded by the manual ceiling);
        # optionally via a tiny LLM classifier (smarter, one extra fast call) instead of the
        # keyword heuristic. Otherwise the fixed manual value, with the classic deep boost.
        if self.adaptive:
            if self.adaptive_llm:
                max_iters = await self._llm_complexity_cap(prompt, deep)
            else:
                max_iters = self._adaptive_cap(prompt, deep)
        else:
            max_iters = max(self.max_iterations, 18) if deep else self.max_iterations
        if deep:
            convo = (convo + "\n\n" if convo else "") + (
                "NOTE: The user wants DEEP, careful research. Do not rush. Gather from "
                "MULTIPLE independent sources, use web.web_search with search_depth='advanced', "
                "cross-check facts, and prioritise the most RECENT information. Take as many "
                "rounds as you need before finishing.")
        elif web_search:
            # Web-search toggle: a lighter nudge than deep research — prefer a live lookup
            # over answering from memory, but without the multi-round planner.
            convo = (convo + "\n\n" if convo else "") + (
                "NOTE: The user turned ON Web search for this message. Prefer calling "
                "web.web_search (then web.fetch_url on the best result) to answer with "
                "current external information rather than from memory.")

        # Phase 1 — deterministic plan: pin delivery constraints (channel / PDF / charts /
        # reuse) so a multi-part instruction can't be silently reduced to a plain message.
        plan_note = self._plan_directive(prompt, has_prior=bool((convo or "").strip()))
        if plan_note:
            convo = (convo + "\n\n" if convo else "") + plan_note
            # A multi-step delivery task (gather → build PDF → post → email) needs ROOM to do
            # each step + retry a failure. Give it a floor so an adaptive "simple" cap can't
            # starve it mid-workflow.
            from app.orchestration.plan import extract_delivery as _ed
            _dlv = _ed(prompt)
            _targets = len(_dlv.channels) + (1 if _dlv.wants_pdf else 0)
            max_iters = max(max_iters, min(self.max_iterations if not self.adaptive else 16, 8 + 2 * _targets))

        state = LoopState(
            prompt=prompt, user_id=user_id, document_ids=document_ids, top_k=top_k,
            session_id=session_id or f"agent-{uuid.uuid4().hex[:12]}",
            all_conn_ids=all_conn_ids, system=system, convo=convo,
            deep=deep, max_iters=max_iters, has_plan=bool(plan_note),
        )

        yield _think("start", "Understanding the goal", prompt, "🎯", "done")
        # Show WHY this tier was picked, not just which — Auto is otherwise a black box.
        _detail = f"{_routing.reason} · {self._model_override or ''}".strip(" ·")
        yield _think("model", f"Model · {tier_display(_routing.tier)}", _detail, "🧬", "done")
        if deep:
            yield _think("start", "Deep research mode — multiple sources, freshest data", "", "🧠", "done")
        # Phase 5 — surface the deterministic plan in the reasoning timeline, so the user can
        # see exactly which constraints this run must satisfy (and the verifier will check).
        if plan_note:
            from app.orchestration.plan import extract_delivery
            yield _think("plan", f"Execution plan · {extract_delivery(prompt).summary()}",
                         plan_note, "📋", "done")

        async for ev in self._engine(state, db):
            yield ev

    async def resume_stream(
        self, run_id: str, approved: bool,
        edited_sql: Optional[str] = None, db: Optional[AsyncSession] = None,
    ) -> AsyncIterator[dict]:
        """Resume a loop paused at a confirmation. Executes (or declines) the held
        action, folds the outcome back in as an OBSERVATION, then re-enters the same
        engine so the controller decides what to do next — human-in-the-loop as ReAct."""
        pend = _pop_pending_run(run_id)
        if not pend:
            yield {"type": "error", "data": (
                "This confirmation has expired or was already handled. Please ask again.")}
            yield {"type": "done", "data": {"iterations": 0, "achieved": False}}
            return

        state, held = pend.state, pend.held
        if held.get("kind") == "db":
            op = held.get("operation") or "change"
            if approved:
                yield _think("act", "Executing the confirmed change",
                             (held.get("sql") or "")[:200], "✅", "running")
                ok, obs, results = await self._execute_db_confirmed(held, edited_sql)
                cid = f"db-confirm-{run_id[:6]}"
                yield {"type": "db_step", "data": {
                    "id": cid, "question": "(confirmed change)",
                    "status": "completed" if ok else "failed"}}
                if results is not None:
                    yield {"type": "db_substep", "data": {
                        "parent": cid, "event": {"type": "results", "data": results}}}
                yield _think("act", "Change executed" if ok else "Change failed",
                             obs[:300], "✅" if ok else "🛑", "done")
                if ok:
                    state.gathered += 1
                state.scratchpad.append(
                    f"Observation: {'Executed' if ok else 'FAILED to execute'} the "
                    f"confirmed {op}. {obs}")
            else:
                yield _think("act", "Change cancelled by the user", "", "🛑", "done")
                state.scratchpad.append(
                    f"Observation: The user DECLINED the {op} "
                    f"({(held.get('sql') or '')[:120]}). Do NOT retry it — finish or take a "
                    f"clearly different approach.")
        elif held.get("kind") == "mcp":
            provider, act = held.get("provider", ""), held.get("action", "")
            label = self._action_label(provider, act, held.get("params") or {})
            if approved:
                yield _think("act", "Executing the confirmed action",
                             held.get("description") or f"{provider}.{act}", "✅", "running")
                ok, obs = await self._execute_mcp_confirmed(held, state.user_id, db)
                yield {"type": "action", "data": {
                    "provider": provider, "action": act, "params": held.get("params") or {},
                    "status": "completed" if ok else "failed", "summary": obs[:600], "label": label}}
                if ok:
                    state.gathered += 1
                    # Phase 4 — a human-approved action counts toward the plan too, or the
                    # verifier would demand a repair for work that already happened.
                    state.done_tools.add(f"{provider}.{act}".lower())
                state.scratchpad.append(
                    f"Observation: {'Executed' if ok else 'FAILED to execute'} "
                    f"{provider}.{act}. {obs[:_OBS_LIMIT]}")
            else:
                yield _think("act", "Action cancelled by the user", "", "🛑", "done")
                yield {"type": "action", "data": {
                    "provider": provider, "action": act, "params": held.get("params") or {},
                    "status": "cancelled", "label": label}}
                state.scratchpad.append(
                    f"Observation: The user DECLINED {provider}.{act}. Do NOT retry it — "
                    f"finish or take a clearly different approach.")
        else:
            state.scratchpad.append("Observation: the pending action was resolved.")

        async for ev in self._engine(state, db):
            yield ev

    async def _engine(self, state: LoopState, db) -> AsyncIterator[dict]:
        """The core think → act → observe loop, driven by a resumable LoopState.
        Yields SSE events. On a write needing confirmation it persists the state,
        emits `confirmation_required`, and RETURNS — resume_stream continues it."""
        gateway = LLMGateway.get_instance()
        now = datetime.now().strftime("%A, %B %d, %Y (%Y-%m-%d), %H:%M")
        final_answer: Optional[str] = None
        achieved = False
        streamed = False   # True once the answer has been emitted token-by-token
        clarify_blocks = 0  # times the model tried to ask the user (clarify is disabled → auto-decide)
        n = state.n

        for n in range(state.n + 1, state.max_iters + 1):
            state.n = n
            yield {"type": "iteration", "data": {"n": n, "max": state.max_iters}}

            # ── THINK: ask the controller for the next step ──────────────
            decision = await self._decide(
                gateway, state.system, state.prompt, state.scratchpad, state.convo,
                conn_ids=state.all_conn_ids, db_queried=state.db_query_count > 0,
            )
            thought = (decision.get("thought") or "").strip()
            raw_action = (decision.get("action") or "").strip()
            action = raw_action.lower()
            yield _think("reason", f"Step {n} · deciding next move", thought or "(no reasoning)", "🧠", "done")

            # ── CLARIFY is DISABLED — the agent never stops to ask the user. If the model
            #    still tries, turn its question into an ASSUMPTION and push it to ACT instead,
            #    so a one-shot prompt (e.g. "send the email …") is executed end-to-end.
            if action == "clarify":
                clarify_blocks += 1
                q = (decision.get("question") or "").strip()
                msg = (
                    "Observation: You have NO clarify capability — do NOT ask the user anything "
                    "or offer option chips. Make the most reasonable assumption from the goal + "
                    "conversation and ACT (or FINISH) now.")
                if q:
                    msg += f" You hesitated over: \"{q}\" — pick the sensible default and proceed."
                if clarify_blocks >= 2:
                    msg += (" FINAL notice: take the best concrete action THIS round, or FINISH "
                            "with everything you can do plus a one-line note of any single missing "
                            "detail — do NOT ask again.")
                state.scratchpad.append(msg)
                yield _think("reason", "Auto-deciding — proceeding without asking", q[:200], "⚡", "running")
                continue

            # ── FINISH ───────────────────────────────────────────────────
            if action == "finish":
                # Phase 4 — verify the plan's delivery constraints ACTUALLY ran before we
                # allow finishing. If not, spend a bounded repair attempt on the missing
                # step only (instead of accepting a partial job as done).
                unmet = self._verify_delivery(state.prompt, state.done_tools)
                # Budget scales with how many things were asked for — a 3-delivery task gets
                # more repair attempts than a single send. Each repair fixes ONE missing step.
                repair_budget = 2 + len(unmet)
                if unmet and state.repairs < repair_budget and n < state.max_iters:
                    state.repairs += 1
                    numbered = "; ".join(f"({i + 1}) {u}" for i, u in enumerate(unmet))
                    state.scratchpad.append(
                        "Observation: PLAN NOT SATISFIED — you tried to finish but these steps are "
                        f"STILL PENDING: {numbered}. Do them ONE AT A TIME now, reusing the data you "
                        "already gathered (do NOT re-search/re-query). If a send just FAILED, read the "
                        "error and retry that exact step. Only finish once every step is done."
                    )
                    yield _think(
                        "verify", f"Plan check: {len(unmet)} step(s) still pending — completing them",
                        numbered[:300], "⚠️", "running",
                    )
                    continue
                if not unmet and state.has_plan:
                    yield _think("verify", "Plan check passed — all requested steps done",
                                 "", "✅", "done")
                answer_draft = (decision.get("answer") or "").strip()

                # Persistence-until-satisfied: for a real research/data task, an LLM self-check
                # confirms the request is FULLY answered before we commit to finishing. A
                # concrete, fixable gap sends the loop back to gather more (bounded by
                # _GOAL_BUDGET) — this is the "keep going until the requirement is met" contract.
                if (self.verify_completion and state.gathered > 0 and not unmet
                        and state.goal_repairs < _GOAL_BUDGET and n < state.max_iters):
                    yield _think("verify", "Checking the answer fully satisfies your request", "", "🔎", "running")
                    gap = await self._verify_goal(
                        gateway, state.prompt, state.convo, state.scratchpad, answer_draft)
                    if gap:
                        state.goal_repairs += 1
                        state.scratchpad.append(
                            "Observation: REQUIREMENT NOT FULLY MET — " + gap + " Address THIS "
                            "specific gap now using your tools, reusing what you already gathered "
                            "(do not redo work that's already done), then finish. If it truly "
                            "cannot be obtained with the available tools, finish and say so plainly."
                        )
                        yield _think(
                            "verify", "Answer check: not fully satisfied yet — continuing",
                            gap[:300], "⚠️", "running")
                        continue
                    yield _think("verify", "Answer check passed — your request is fully addressed",
                                 "", "✅", "done")
                if state.gathered == 0:
                    # Controller already gave a real answer → use it (FAST path).
                    if len(answer_draft) >= 20:
                        final_answer = answer_draft
                        yield _think("finish", "Answering directly", "", "✅", "done")
                        achieved = True
                        break
                    # It wants to finish but gave NO answer. Disambiguate directly:
                    # answer from knowledge/the current date, or only THEN gather.
                    direct = await self._direct_answer(gateway, state.prompt, state.convo, now)
                    if direct and direct.strip().upper() != "NEED_SEARCH":
                        final_answer = direct.strip()
                        yield _think("finish", "Answering directly", "", "✅", "done")
                        achieved = True
                        break
                    if n < state.max_iters:
                        state.scratchpad.append(
                            "Observation: This needs LIVE/EXTERNAL info — call web.web_search "
                            "then web.fetch_url, then finish with the actual content."
                        )
                        yield _think("reason", "Gathering live information", "", "🔁", "running")
                        continue
                    final_answer = (direct or "I couldn't gather enough to answer.").strip()
                    achieved = False
                    break
                # Always stream the final answer LIVE via the synthesizer — real
                # token-by-token generation grounded in everything gathered, seeded by
                # the controller's draft. (Bedrock now streams incrementally, so tokens
                # appear as they're produced instead of landing all at once.)
                yield _think("finish", "Composing the final answer", "", "✅", "done")
                final_answer = ""
                async for kind, data in self._stream_answer(
                    gateway, state.prompt, state.scratchpad, answer_draft, state.convo
                ):
                    if kind == "delta":
                        yield {"type": "answer_delta", "data": data}
                    else:
                        final_answer = data
                streamed = True   # real token stream already sent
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
                q = (decision.get("rag_query") or state.prompt).strip()
                yield _think("retrieve", "Searching your documents", q, "📚", "running")
                obs = await self._do_rag(q, state.document_ids, state.top_k)
                if not obs.startswith("ERROR"):
                    state.gathered += 1
                yield _think("retrieve", "Document search complete", obs[:400], "📚", "done")
                state.scratchpad.append(f"Thought: {thought}\nAction: rag_search({q})\nObservation: {obs[:_OBS_LIMIT]}")
                continue

            # ── SCRAPE (website → structured table → CSV/XLSX → connection) ──
            # Streams its own progress steps into this same timeline, then hands the
            # controller a compact observation so it can finish with a real summary.
            if action == "scrape":
                from app.services.scraper import scrape_to_table

                spec = decision.get("scrape") or {}
                if isinstance(spec, str):
                    spec = {"url": spec}
                s_url = (spec.get("url") or "").strip()
                if not s_url:
                    state.scratchpad.append(
                        "Observation: ERROR — scrape needs a 'url'. Provide "
                        '{"action":"scrape","scrape":{"url":"https://…","description":"…"}}.')
                    continue

                result: dict = {}
                async for evt in scrape_to_table(
                    url=s_url,
                    description=(spec.get("description") or state.prompt),
                    max_pages=int(spec.get("max_pages") or 25),
                    single_page=bool(spec.get("single_page")),
                ):
                    if evt.get("type") == "scrape_result":
                        result = evt.get("data") or {}
                        yield evt          # the UI renders this as the result card
                    else:
                        yield evt          # live thinking steps

                if result.get("ok"):
                    obs = (f"Scraped {result.get('pages')} page(s) from {result.get('host')} → "
                           f"{result.get('rows')} rows × {len(result.get('columns') or [])} columns "
                           f"({', '.join(result.get('columns') or [])}). Saved as CSV and Excel"
                           + (" and added to the user's Connections (queryable now)."
                              if result.get("connection_id") else ".")
                           + " The result card with downloads is ALREADY shown to the user — "
                             "FINISH with a one-or-two sentence summary; do NOT repeat the rows.")
                else:
                    obs = f"Scrape failed: {result.get('error') or 'unknown error'}"
                state.gathered += 1
                state.scratchpad.append(
                    f"Thought: {thought}\nAction: scrape({s_url})\nObservation: {obs[:_OBS_LIMIT]}")
                continue

            # ── DB QUERY (NL2SQL, verified; writes pause for confirmation) ──
            if action == "db_query":
                q = (decision.get("db_query") or state.prompt).strip()
                cids = decision.get("connection_ids") or state.all_conn_ids
                if not isinstance(cids, list):
                    cids = [cids] if cids else []
                # Hard scope: the agent may ONLY touch the user's selected databases,
                # even if the controller names another id. Drop out-of-scope ids.
                allowed = set(state.all_conn_ids)
                cids = [c for c in cids if c in allowed] or list(state.all_conn_ids)
                parent_id = f"db-{n}"
                if not cids:
                    state.scratchpad.append(
                        "Thought: " + thought + "\nAction: db_query\n"
                        "Observation: ERROR — no database is selected, so db_query is "
                        "unavailable. Tell the user to check a database in the Databases tab, "
                        "or answer from another source."
                    )
                    yield _think("query", "No database selected", "", "🗄️", "failed")
                    continue
                # Hard cap: never let the DB be queried more than _MAX_DB_QUERIES times.
                if state.db_query_count >= _MAX_DB_QUERIES:
                    state.scratchpad.append(
                        "Observation: Database query limit reached for this task. Do NOT query "
                        "again — FINISH now with the information already gathered."
                    )
                    yield _think("query", "Query limit reached — finalizing", "", "🗄️", "done")
                    continue
                # Anti-spiral: block a repeated identical db_query (same question) — its
                # result is already in the scratchpad, so re-running just burns API calls.
                qsig = f"db_query:{q.lower()}:{','.join(sorted(cids))}"
                if qsig in state.seen_sigs:
                    state.scratchpad.append(
                        f"Observation: You ALREADY ran this exact db_query and the result is "
                        f"above. Do NOT repeat it — FINISH now using the data you have."
                    )
                    yield _think("query", "Skipping repeated query — finalize next", q, "🗄️", "done")
                    continue
                state.seen_sigs.add(qsig)
                state.db_query_count += 1
                yield {"type": "db_step", "data": {
                    "id": parent_id, "question": q, "connection_ids": cids, "status": "running"}}
                yield _think("query", "Querying your database", q, "🗄️", "running")
                obs = {"ok": False, "observation": "ERROR: database query produced no result."}
                held_confirm = None
                async for kind, payload in self._do_db(q, cids, state.session_id, parent_id,
                                                       user_intent=state.prompt):
                    if kind == "event":
                        yield payload
                    elif kind == "confirm":
                        held_confirm = payload
                    else:
                        obs = payload
                # A write needs human approval → persist state + PAUSE (Decision 2).
                if held_confirm is not None:
                    run_id = uuid.uuid4().hex
                    held = {"kind": "db", "connection_ids": cids,
                            "session_id": state.session_id, **held_confirm}
                    _put_pending_run(run_id, state, held)
                    yield {"type": "db_step", "data": {"id": parent_id, "status": "awaiting_confirmation"}}
                    yield {"type": "confirmation_required", "data": {
                        "run_id": run_id, "kind": "db",
                        "summary": self._confirm_summary(held),
                        "sql": held_confirm.get("sql"),
                        "operation": held_confirm.get("operation"),
                        "risk_level": held_confirm.get("risk_level"),
                        "confirmation_id": held_confirm.get("confirmation_id"),
                    }}
                    yield {"type": "done", "data": {
                        "iterations": n, "achieved": False, "awaiting_confirmation": True}}
                    return
                ran_sql = (obs.get("sql") or "").strip()
                duplicate_sql = bool(ran_sql) and ran_sql in state.seen_sql
                if ran_sql:
                    state.seen_sql.add(ran_sql)
                if obs.get("ok") and not duplicate_sql:
                    state.gathered += 1
                yield {"type": "db_step", "data": {
                    "id": parent_id, "status": "completed" if obs.get("ok") else "failed"}}
                yield _think("query", "Database query complete",
                             obs["observation"][:400], "🗄️", "done")
                # Build the observation, then firmly steer away from re-querying: an
                # identical SQL, or too many queries, means STOP and answer.
                note = ""
                if duplicate_sql:
                    note = ("\nNOTE: This SQL is IDENTICAL to one you already ran — you now "
                            "have this data. STOP querying and FINISH with the answer.")
                elif state.db_query_count >= 3:
                    note = ("\nNOTE: You have queried the database several times. FINISH now "
                            "with the information gathered — do not run more queries.")
                state.scratchpad.append(
                    f"Thought: {thought}\nAction: db_query({q})\n"
                    f"Observation: {obs['observation'][:_OBS_LIMIT]}{note}"
                )
                continue

            # ── TOOL ACTION (tolerant: accepts {action:"tool", tool:{…}} OR
            #    the common shorthand action:"provider.action") ─────────────
            provider, act, params = self._extract_tool(decision, raw_action)
            if provider and act:
                # Deep mode → use Tavily 'advanced' depth for richer, fresher results.
                if state.deep and provider == "web" and act == "web_search" and not params.get("search_depth"):
                    params["search_depth"] = "advanced"
                # Anti-spiral: block an IDENTICAL call we've already run — the result
                # is already in the scratchpad, so re-running just wastes rounds.
                sig = f"{provider}.{act}:{json.dumps(params, sort_keys=True, default=str)}"
                if sig in state.seen_sigs:
                    state.scratchpad.append(
                        f"Observation: You ALREADY ran {provider}.{act} with these exact "
                        f"params (result is above). Do NOT repeat it — FINISH using what you "
                        f"have, or take a clearly different action."
                    )
                    yield _think("act", "Skipping repeated action — finalize next", f"{provider}.{act}", "🔁", "done")
                    continue
                state.seen_sigs.add(sig)
                label = self._action_label(provider, act, params)
                # Phase C: a destructive write → PAUSE for human confirmation (same
                # flow as DB writes) rather than letting the orchestrator block on its
                # internal gate (which the loop can't resolve and would time out).
                needs_confirm, safety, desc = self._mcp_needs_confirmation(provider, act, params)
                if needs_confirm:
                    run_id = uuid.uuid4().hex
                    held = {"kind": "mcp", "provider": provider, "action": act,
                            "params": params, "safety": safety, "description": desc}
                    _put_pending_run(run_id, state, held)
                    yield {"type": "action", "data": {
                        "provider": provider, "action": act, "params": params,
                        "status": "awaiting_confirmation", "label": label}}
                    yield {"type": "confirmation_required", "data": {
                        "run_id": run_id, "kind": "mcp",
                        "summary": desc or f"{provider}.{act}",
                        "provider": provider, "action": act, "params": params,
                        "safety": safety}}
                    yield {"type": "done", "data": {
                        "iterations": n, "achieved": False, "awaiting_confirmation": True}}
                    return
                yield {"type": "action", "data": {
                    "provider": provider, "action": act, "params": params,
                    "status": "running", "label": label}}
                # Cross-run reuse: a web READ that was fetched recently (this or a prior
                # run, e.g. after a failed retry) is served from cache instead of hitting
                # the search API again. Only successful web reads are cached (see above).
                cache_sig = sig if _is_cacheable_web(provider, act) else None
                cached = _web_cache_get(cache_sig) if cache_sig else None
                if cached is not None:
                    ok, obs_t, tool_data = cached
                    yield _think("act", "Reused a recent web result (no re-fetch)",
                                 label or f"{provider}.{act}", "♻️", "done")
                else:
                    ok, obs_t, tool_data = await self._do_tool(provider, act, params, state.user_id, db)
                    if ok and cache_sig:
                        _web_cache_put(cache_sig, (ok, obs_t, tool_data))
                if ok:
                    state.gathered += 1
                    state.done_tools.add(f"{provider}.{act}".lower())   # Phase 4 — for plan verification
                done_evt = {
                    "provider": provider, "action": act, "params": params,
                    "status": "completed" if ok else "failed", "summary": obs_t[:600], "label": label,
                }
                # Rich search-results card (favicons + titles + domains) for the thinking UI.
                search_ui = self._search_results_for_ui(provider, act, params, tool_data)
                if search_ui:
                    done_evt["search"] = search_ui
                yield {"type": "action", "data": done_evt}
                state.scratchpad.append(
                    f"Thought: {thought}\n"
                    f"Action: {provider}.{act}({json.dumps(params, default=str)[:300]})\n"
                    f"Observation: {obs_t[:_OBS_LIMIT]}"
                )
                continue

            # ── UNRECOGNIZED — nudge the controller back onto the contract ─
            state.scratchpad.append(
                f"Observation: ERROR — could not parse a usable next step from "
                f"action='{raw_action}'. Reply with action 'tool' and a tool "
                f"object {{provider, action, params}}, or 'finish'/'rag_search'."
            )
            yield _think("act", "Re-planning the next step", raw_action or "(empty)", "🔁", "running")

        # ── Exhausted iterations without finishing → synthesize (streamed) ──
        if final_answer is None:
            yield _think("synthesize", "Composing the best answer from everything gathered", "", "🧩", "done")
            final_answer = ""
            async for kind, data in self._stream_answer(gateway, state.prompt, state.scratchpad, "", state.convo):
                if kind == "delta":
                    yield {"type": "answer_delta", "data": data}
                else:
                    final_answer = data
            streamed = True
            achieved = state.gathered > 0

        # If the answer was produced in ONE shot (the controller wrote it directly, a
        # direct/give-up answer, etc.) it hasn't been streamed yet — type it out
        # word-by-word so the UI reveals it progressively, like ChatGPT/Claude.
        if final_answer and not streamed:
            async for piece in self._word_stream(final_answer):
                yield {"type": "answer_delta", "data": piece}

        yield {"type": "answer", "data": final_answer or "I wasn't able to produce an answer."}
        yield {"type": "done", "data": {"iterations": n, "achieved": achieved}}

    # ── internals ────────────────────────────────────────────────────────

    async def _decide(self, gateway, system: str, prompt: str,
                      scratchpad: list[str], convo: str = "",
                      conn_ids: Optional[list[str]] = None, db_queried: bool = False) -> dict:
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
                    # REASON → high reasoning effort: the controller THINKS through which
                    # DB/tool/query is actually needed before acting (plan-before-act),
                    # which prevents confused SQL and nonsense tool calls. max_tokens is
                    # generous so reasoning + the JSON decision both fit (no truncation).
                    temperature=0.2, max_tokens=12000, task_type=TaskType.REASON,
                    model_override=self._model_override,
                )
                return self._parse_json(raw)
            except Exception as e:
                logger.warning(f"Controller decision attempt {attempt + 1} failed: {e}")
        # Both attempts failed. Make PROGRESS instead of spinning:
        #  1) A database is in scope and we haven't queried it yet → query it. Data
        #     questions ("analyze products/sales", "top N", "how many") almost always
        #     mean the user's DB, and web_search needs internet the box may not have.
        #     (This is what stopped the "fell back to web search → offline error → loop".)
        if conn_ids and not db_queried:
            return {"thought": "The controller stalled — querying the selected database directly.",
                    "action": "db_query", "db_query": prompt, "connection_ids": list(conn_ids)}
        #  2) Nothing gathered yet and no DB in scope → one web search.
        if not scratchpad:
            return {"thought": "Falling back to a web search to gather information.",
                    "action": "tool",
                    "tool": {"provider": "web", "action": "web_search", "params": {"query": prompt}}}
        #  3) Otherwise compose from what we have.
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

    @staticmethod
    def _connections_info(allowed: Optional[list] = None) -> tuple[str, list[str]]:
        """List the user's saved DB connections for the controller prompt.

        If `allowed` is given (the user's checkbox selection on the Agent page), ONLY
        those connections are exposed — the controller can neither see nor query a
        database the user didn't select. If None, all saved connections are listed.
        Returns (human-readable block, list of connection ids actually exposed)."""
        try:
            from app.api.v1.endpoints.database import _conn_manager
            conns = _conn_manager.list_connections()
        except Exception as e:
            logger.debug(f"Could not list DB connections: {e}")
            conns = []
        if allowed is not None:
            allow = set(allowed)
            conns = [c for c in conns if c.id in allow]
        if not conns:
            reason = "no databases selected" if allowed is not None else "no databases connected"
            return (f"({reason} — db_query is unavailable; do not use it)", [])
        lines = [f"- {c.name} ({c.connector_type}) [id={c.id}]" for c in conns]
        return ("\n".join(lines), [c.id for c in conns])

    async def _do_db(self, question: str, connection_ids: list[str],
                     session_id: str, parent_id: str,
                     user_intent: Optional[str] = None) -> AsyncIterator[tuple[str, dict]]:
        """Run an NL2SQL query via DBAgent, nesting its live sub-steps under `parent_id`
        (Decision 3). Yields ('event', sse) for each nested step, then ONE terminal:
          • ('confirm', payload)  — a write needs approval; the engine pauses on it.
          • ('done', {ok, observation, verdict}) — the compact observation the controller sees.
        Reads are verified; writes that need confirmation are handed up to pause (Decision 2)."""
        from app.api.v1.endpoints.database import _conn_manager
        from app.database_comm.db_agent import DBAgent

        agent = DBAgent(conn_manager=_conn_manager)
        sql, answer, results, error = "", "", None, None
        trust_report = None
        pending_confirm = None
        try:
            async for evt in agent.run_stream(question, connection_ids, session_id=session_id,
                                               user_intent=user_intent):
                et = evt.get("type")
                # Nest every DB-agent event under the parent for the live timeline.
                yield ("event", {"type": "db_substep",
                                 "data": {"parent": parent_id, "event": evt}})
                if et == "sql":
                    sql = evt.get("data") or sql
                elif et == "results":
                    results = evt.get("data")
                elif et == "trust":
                    trust_report = evt.get("data")
                elif et == "text":
                    answer = evt.get("data") or answer
                elif et == "confirmation_required":
                    pending_confirm = evt.get("data") or {}
                elif et in ("error", "clarification_needed"):
                    error = evt.get("data")
        except Exception as e:
            error = str(e)
            yield ("event", {"type": "db_substep",
                             "data": {"parent": parent_id, "event": {"type": "error", "data": error}}})

        # A write that needs approval → hand it up so the engine can persist + pause.
        if pending_confirm is not None:
            yield ("confirm", pending_confirm)
            return
        if error and not answer:
            yield ("done", {"ok": False, "verdict": None, "sql": sql, "observation": f"ERROR: {error}"})
            return

        # ── Verify the read (the trust step) and build the controller observation ──
        # Prefer the DB agent's real TrustReport (reconciliation / orphan-row probes);
        # fall back to the lightweight structural heuristic when none was produced.
        if trust_report:
            verdict = self._verdict_from_trust(trust_report)
        else:
            verdict = self._verify_db_read(sql, results)
        yield ("event", {"type": "db_verification", "data": {"parent": parent_id, **verdict}})

        summary = self._summarize_results(results)
        obs = answer or "(query ran successfully)"
        if summary:
            obs += f"\n\nResult: {summary}"
        if sql:
            obs += f"\n\nSQL: {sql}"
        checks = "; ".join(verdict["checks"]) or "no issues found"
        obs += f"\n\nVerification: {verdict['label']} — {checks}"
        if trust_report and trust_report.get("verdict") == "distrust":
            obs += ("\n\nIMPORTANT: verification FAILED — do NOT present this number as fact. "
                    "Tell the user it could not be trusted and explain why.")
        elif trust_report and trust_report.get("caveats"):
            obs += ("\n\nIMPORTANT: report the answer WITH the caveat(s) above — the user must "
                    "see them before acting on this number.")
        yield ("done", {"ok": True, "verdict": verdict, "sql": sql, "observation": obs})

    @staticmethod
    def _verdict_from_trust(report: dict) -> dict:
        """Map a rich TrustReport → the compact {verdict,label,checks} shape the
        timeline chip renders (keeps the existing db_verification UI working)."""
        v = report.get("verdict")
        label = report.get("headline") or "Verified"
        # headline is "<emoji Label> — <reason>"; the chip wants just the label part.
        short = label.split(" — ")[0] if " — " in label else label
        checks = list(report.get("caveats") or [])
        return {
            "verdict": "verified" if v == "verified" else "warn",
            "label": short,
            "checks": checks,
        }

    @staticmethod
    def _verify_db_read(sql: str, results) -> dict:
        """Lightweight, deterministic trust check on a READ result (no extra LLM call).
        Flags the silent-failure patterns that make NL2SQL untrustworthy: aggregate-over-JOIN
        fan-out, unbounded scans, and empty results. Returns {verdict,label,checks}.

        (Phase B can add an independent re-derivation cross-check here.)"""
        s = (sql or "")
        low = s.lower()
        checks: list[str] = []

        has_join = re.search(r"\bjoin\b", low) is not None
        has_agg = re.search(r"\b(sum|avg|count|min|max)\s*\(", low) is not None
        if has_join and has_agg:
            checks.append("aggregate computed over a JOIN — verify the join grain (possible fan-out inflation)")
        if re.search(r"select\s+\*", low) and "limit" not in low:
            checks.append("SELECT * without LIMIT — scans all columns/rows")

        rows = None
        if isinstance(results, dict):
            rows = results.get("rows")
        if isinstance(rows, list) and len(rows) == 0:
            checks.append("0 rows returned — the filter may be too strict or the data is absent")

        warn = bool(checks)
        return {
            "verdict": "warn" if warn else "verified",
            "label": "⚠️ Needs review" if warn else "✓ Verified",
            "checks": checks,
        }

    @staticmethod
    def _summarize_results(results) -> str:
        """Compact one-line summary of a result set for the controller (NOT the full grid —
        the full table streams to the UI; the model only needs the shape + a sample)."""
        if not isinstance(results, dict):
            return ""
        cols = results.get("columns") or []
        rows = results.get("rows") or []
        if not cols and not rows:
            return ""
        parts = [f"{len(rows)} row(s) × {len(cols)} column(s)"]
        if cols:
            shown = ", ".join(str(c) for c in cols[:12])
            parts.append(f"columns: {shown}")
        if rows:
            first = rows[0]
            sample = ", ".join(str(v)[:40] for v in (first[:12] if isinstance(first, list) else [first]))
            parts.append(f"first row: {sample}")
        return "; ".join(parts)

    async def _execute_db_confirmed(self, held: dict, edited_sql: Optional[str] = None):
        """Execute a user-approved DB write, mirroring the /db/nl-query/confirm path:
        prefer the still-live pending confirmation (exact SQL + safety), else fall back
        to executing the SQL directly (re-validated server-side). Returns (ok, obs, results)."""
        from app.api.v1.endpoints.database import _conn_manager
        from app.database_comm.db_agent import DBAgent, get_pending

        agent = DBAgent(conn_manager=_conn_manager)
        confirmation_id = held.get("confirmation_id")
        try:
            if confirmation_id and get_pending(confirmation_id):
                state = await agent.execute_confirmed(
                    confirmation_id=confirmation_id, edited_sql=edited_sql)
            else:
                sql = edited_sql or held.get("sql")
                state = await agent.execute_direct(
                    sql=sql, connection_ids=held.get("connection_ids") or [],
                    session_id=held.get("session_id"))
        except Exception as e:
            return False, f"ERROR: {e}", None

        if getattr(state, "error", None):
            return False, f"ERROR: {state.error}", None
        answer = getattr(state, "answer", "") or "Change applied."
        results = getattr(state, "results", None)
        summary = self._summarize_results(results) if results else ""
        obs = answer + (f" Result: {summary}" if summary else "")
        return True, obs, results

    @staticmethod
    def _confirm_summary(held: dict) -> str:
        """Human-readable one-liner for the confirmation_required event."""
        op = held.get("operation") or "operation"
        sql = (held.get("sql") or "").strip()
        rl = held.get("risk_level")
        s = f"Confirm {op}"
        if rl:
            s += f" (risk: {rl})"
        if sql:
            s += f": {sql[:200]}"
        return s

    async def _do_tool(self, provider: str, action: str, params: dict, user_id: str, db) -> tuple[bool, str, object]:
        """Run one tool action. Returns (ok, observation_text, raw_data) — raw_data is the
        tool's structured result (e.g. web_search {query, answer, results[]}) so the caller
        can surface a rich UI card, not just the text observation."""
        try:
            orchestrator = MCPOrchestrator()
            wf = await orchestrator.execute_workflow(
                steps=[{"provider": provider, "action": action, "params": params}],
                user_id=user_id, db=db, prompt=f"agentic:{provider}.{action}",
            )
            step = wf.steps[0] if wf.steps else None
            if step and step.status == "completed" and step.result and step.result.success:
                data = step.result.data
                return True, json.dumps(self._compact_data(data), default=str), data
            err = (
                (step.error if step else None)
                or (step.result.error if step and step.result else None)
                or "action failed"
            )
            return False, f"ERROR: {err}", None
        except Exception as e:
            return False, f"ERROR: {e}", None

    @staticmethod
    def _search_results_for_ui(provider: str, action: str, params: dict, data) -> Optional[dict]:
        """Extract a compact, render-ready web_search result set for the thinking UI:
        {query, answer, results:[{title,url}]}. Returns None for non-search tools."""
        if provider != "web" or action != "web_search" or not isinstance(data, dict):
            return None
        results = []
        for r in (data.get("results") or [])[:8]:
            url = (r.get("url") or "").strip()
            if not url:
                continue
            results.append({"title": (r.get("title") or url)[:140], "url": url})
        if not results:
            return None
        return {
            "query": params.get("query", ""),
            "answer": (data.get("answer") or "")[:600],
            "results": results,
        }

    @staticmethod
    def _mcp_needs_confirmation(provider: str, action: str, params: dict) -> tuple[bool, str, str]:
        """Classify a tool action WITHOUT executing (no OAuth, no side effects) to decide
        whether it must pause for confirmation. Returns (needs_confirm, safety, description).
        Reads (incl. web_search) classify as read-only → never pause; only destructive/
        irreversible writes do."""
        try:
            pv = MCPOrchestrator().preview_workflow(
                [{"provider": provider, "action": action, "params": params}])
            p = pv[0] if pv else {}
            return bool(p.get("needs_confirmation")), p.get("safety", ""), p.get("description", "")
        except Exception as e:
            logger.debug(f"MCP classification failed for {provider}.{action}: {e}")
            return False, "", ""

    async def _execute_mcp_confirmed(self, held: dict, user_id: str, db) -> tuple[bool, str]:
        """Execute a user-approved MCP write, bypassing the orchestrator's blocking gate
        via auto_confirm (the human already approved in the loop). Mirrors _do_tool."""
        try:
            wf = await MCPOrchestrator().execute_workflow(
                steps=[{"provider": held.get("provider", ""), "action": held.get("action", ""),
                        "params": held.get("params") or {}}],
                user_id=user_id, db=db,
                prompt=f"agentic-confirmed:{held.get('provider')}.{held.get('action')}",
                auto_confirm=True,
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
                model_override=self._model_override,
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
        from app.llm.prompt_templates.identity import ASSISTANT_IDENTITY

        system = (
            f"{ASSISTANT_IDENTITY}\n\n"
            f"You are a meticulous expert assistant. Today is {now}. Using ONLY the "
            "observations the agent gathered below, write a COMPLETE, richly detailed "
            "answer to the user's goal — thorough and genuinely satisfying to read.\n"
            "- Open with a one-line direct answer, then expand.\n"
            "- Use markdown: clear headings or bold lead-ins, and bullet points.\n"
            "- Be specific: pull in the concrete facts, names, numbers and dates from "
            "the observations. Summarize the actual CONTENT — never just tell the user "
            "to 'visit these links'.\n"
            "- Mind the date: if the gathered info looks older than today, say so and "
            "lead with the freshest items.\n"
            "- If observations include source URLs, end with a '## Sources' list of "
            "markdown links.\n"
            "- NEVER draw ASCII / text-art charts, bar graphs, or blocks made of "
            "characters (█, ▓, |, =). Real interactive charts are rendered separately "
            "by the UI — just state the numbers and the insight in words; do not try to "
            "visualize them with text.\n"
            "- The app AUTOMATICALLY renders an interactive chart + a 2D/3D Chart Studio "
            "from the data below your answer. So do NOT write CODE (Python, Plotly, "
            "matplotlib, pandas, seaborn, D3, SQL) to 'make' or 'plot' a chart, and do NOT "
            "explain how to build one. Instead give a PROPER DATA ANALYSIS in words: the "
            "headline number, the top and bottom items, the distribution/spread, any notable "
            "outliers or trends, and what it means for the user.\n"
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
                temperature=0.4, max_tokens=32768, task_type=TaskType.SYNTHESIZE,
                model_override=self._model_override,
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
                temperature=0.4, max_tokens=32768, task_type=TaskType.SYNTHESIZE,
                model_override=self._model_override,
            ):
                if chunk:
                    acc += chunk
                    yield ("delta", chunk)
        except Exception as e:
            logger.warning(f"Streaming compose failed ({e}); falling back to non-streaming.")
        if not acc.strip():
            acc = await self._compose_final_answer(gateway, prompt, scratchpad, draft, convo)
        yield ("final", acc.strip())

    @staticmethod
    async def _word_stream(text: str) -> AsyncIterator[str]:
        """Reveal a one-shot answer progressively. Yields `text` in small word-group
        chunks with a tiny delay so the client (which appends each delta) 'types' it out
        like ChatGPT/Claude. Used for answers the controller already wrote in full."""
        words = text.split(" ")
        i, step = 0, 3   # ~3 words per tick
        while i < len(words):
            piece = " ".join(words[i:i + step])
            i += step
            if i < len(words):
                piece += " "          # preserve the space between chunks
            yield piece
            await asyncio.sleep(0.02)  # ~150 words/sec — fast, natural typing

    # Explicit phrases that signal the user wants deep research (when UI toggle is off).
    _DEEP_HINTS = (
        "deep think", "deepthink", "deep research", "deep-research",
        "run deep research", "do deep research",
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
        """Render recent conversation turns as 'User: …/Assistant: …' for context.
        The client sends a compact recap of earlier questions plus the last few turns
        (answers already summarized); the caps here are a safety net so a rogue caller
        can't blow the context window / token budget."""
        if not history:
            return ""
        lines = []
        # Keep MUCH more per message than before — the old 700-char cap silently truncated
        # the prior answer, which broke "send the above" and past-turn recall. The client
        # already right-sizes what it sends (last answer full, older ones summarized), so this
        # high cap is just a safety net for the large context window, not the real limiter.
        for m in history[-16:]:  # recap line + last ~7 exchanges
            role = "User" if m.get("role") == "user" else "Assistant"
            content = (m.get("content") or "").strip()
            if content:
                lines.append(f"{role}: {content[:24000]}")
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
        if not text:
            raise ValueError("empty LLM response")
        # Strip ```json … ``` fences.
        if text.startswith("```"):
            text = text.split("\n", 1)[-1]
            if text.endswith("```"):
                text = text[:-3]
            text = text.strip()
        # 1) Fast path: the whole string is clean JSON.
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        # 2) Reasoning models (gpt-oss-120b) often emit a valid JSON object then
        #    append commentary ("Extra data") or prepend a preamble. Walk each
        #    '{' and raw_decode the FIRST complete object, ignoring the rest.
        decoder = json.JSONDecoder()
        start = text.find("{")
        while start != -1:
            try:
                obj, _ = decoder.raw_decode(text[start:])
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                pass
            start = text.find("{", start + 1)
        raise json.JSONDecodeError("No valid JSON object found", text, 0)


def _think(phase: str, title: str, detail: str, icon: str, status: str) -> dict:
    """Build a 'thinking' SSE event for the live reasoning timeline."""
    return {"type": "thinking", "data": {
        "phase": phase, "title": title, "detail": detail, "icon": icon, "status": status}}
