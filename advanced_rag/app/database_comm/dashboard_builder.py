"""
dashboard_builder.py
====================
Whole-database dashboard generation.

Given a connection, an LLM inspects the schema and PLANS ~6 analytical questions
(aggregations, trends, top-N, breakdowns) that each yield a good chart. Each question
is then answered by the existing NL→SQL DB agent, so every panel is a REAL, verified
query result with the same trust + chart-critic guarantees as a normal db_query.

Streamed as events so the UI reveals panels as they finish:
    {"type": "plan",  "questions": [...]}     # the planned analytics
    {"type": "panel", "panel": {...}}         # one finished, verified panel
    {"type": "error", "error": "..."}         # a panel/plan failed (non-fatal)
    {"type": "done",  "count": N}             # all panels done

A "panel" carries only column names + rows + the chart spec (never re-derived data),
so the frontend renders it straight through MiniDashboard, exactly like a db_query result.
"""
from __future__ import annotations

import json
import re
from typing import AsyncIterator, Optional

from loguru import logger

from app.llm.gateway import LLMGateway
from app.llm.task_router import TaskType

# Keep the payload small: charts aggregate client-side, so a few hundred rows is plenty.
_MAX_ROWS_PER_PANEL = 300
# A denser dashboard reads more like a real BI report (KPI band + a packed grid of tiles).
_DEFAULT_PANELS = 8
_MIN_PANELS, _MAX_PANELS = 3, 14

# Dynamic sizing — the dashboard is NOT a fixed 6/8. The panel count scales to what the user
# actually asked for (and is then bounded by how many good analytics the DB can answer).
_COUNT_RE = re.compile(r"\b(\d{1,2})\s*(charts?|panels?|dashboards?|graphs?|visuali[sz]ations?|kpis?|metrics?)\b", re.I)
_BREADTH_RE = re.compile(
    r"\b(full|complete|comprehensive|entire|everything|deep|detailed|thorough|in[-\s]?depth|"
    r"exhaustive|360|all\s+(the\s+)?(charts?|analytics?|analysis|metrics?|angles?))\b", re.I)
_NARROW_RE = re.compile(r"\b(just|only|single|one\s+chart|quick|brief|simple|focus(ed)?\s+on)\b", re.I)


def _panels_for_goal(goal: str) -> int:
    """How many panels this request wants — dynamic, not a fixed number.

    Priority: an explicit count ("give me 5 charts") → that; a breadth cue ("full/complete/
    comprehensive analysis") → a big board; a narrow/short ask → a focused few; else a solid
    default. The planner then over-plans and the DB decides how many it can actually answer,
    so a small database naturally yields fewer panels."""
    g = (goal or "").strip()
    if not g:
        return _DEFAULT_PANELS
    m = _COUNT_RE.search(g)
    if m:
        try:
            return max(_MIN_PANELS, min(_MAX_PANELS, int(m.group(1))))
        except ValueError:
            pass
    if _BREADTH_RE.search(g):
        return 12
    if _NARROW_RE.search(g) or len(g.split()) <= 5:
        return 4
    return 7


def _parse_str_array(text: str) -> list[str]:
    """Extract a JSON array of strings from an LLM reply (tolerates fences / preamble)."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        if text.endswith("```"):
            text = text[:-3]
    try:
        arr = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\[.*\]", text, re.DOTALL)
        if not m:
            return []
        try:
            arr = json.loads(m.group(0))
        except json.JSONDecodeError:
            return []
    if not isinstance(arr, list):
        return []
    return [str(x).strip() for x in arr if str(x).strip()]


async def plan_questions(schema_text: str, goal: str = "", n: int = _DEFAULT_PANELS) -> list[str]:
    """Ask the LLM for analytical questions that each make a good chart.

    We OVER-plan (request more than we need) because some questions won't be answerable
    (empty result, relative-date filter on old data, a join the agent can't form). The
    caller runs them until it has `n` successful panels, so extra candidates raise yield.
    """
    gateway = LLMGateway.get_instance()
    n_plan = n + 4  # over-plan so dropped/empty questions still leave enough good panels
    system = (
        "You are a senior analytics engineer designing an EXECUTIVE DASHBOARD from a SQL "
        f"database. Propose {n_plan} DISTINCT analytical questions. Each MUST map to a clean, "
        "non-degenerate chart. Every question must satisfy ALL of these HARD RULES:\n"
        "1. Return a DIMENSION + an AGGREGATED MEASURE — GROUP BY a real descriptive column "
        "(category, name, status, region, month) and aggregate with COUNT / SUM / AVG. Aim "
        "for 2–30 groups.\n"
        "2. For rankings, ask 'Top 10 <things> by <measure>' — NEVER 'which single X is the "
        "highest/most/lowest/best'. A single-entity superlative yields a one-row or true/false "
        "flag result that cannot be charted.\n"
        "3. For trends, bucket a DATE column explicitly by MONTH or YEAR (e.g. 'monthly "
        "revenue', 'orders per year') over the FULL history — never 'last 12 months'/'this "
        "year' (the data may be historical).\n"
        "4. Group ONLY by descriptive columns. NEVER group by, rank by, or ask about: boolean/"
        "flag columns (is_*, has_*, *_flag, true/false, 0/1); ID columns (…_id — use the "
        "human-readable name column instead); or free-text / near-unique keys.\n"
        "5. Use the EXACT table + column names from the schema; prefer columns whose example "
        "values are shown. Plain business English, NO SQL, NO single-value questions.\n\n"
        "COVERAGE — span these angles across the set (only what the schema supports):\n"
        "  • revenue / sales trend over time    • top categories or products by revenue\n"
        "  • records or orders by status/type    • breakdown by geography (state/country/city)\n"
        "  • average value (AOV, avg rating) by group   • volume (counts) by a dimension\n"
        "Return ONLY a JSON array of question strings — no prose."
    )
    user = (
        f"SCHEMA:\n{schema_text}\n\n"
        f"FOCUS: {goal or 'a broad executive overview of the whole database'}\n\n"
        f"Return {n_plan} questions as a JSON array of strings."
    )
    try:
        raw = await gateway.generate(
            prompt=user, system_instruction=system,
            temperature=0.3, max_tokens=1500, task_type=TaskType.REASON,
        )
        qs = _parse_str_array(raw)
    except Exception as e:
        logger.warning(f"Dashboard planning failed: {e}")
        qs = []
    return qs[:n_plan]


_FLAG_VALUES = {"true", "false", "0", "1", "yes", "no", "t", "f"}


def _weak_panel(columns: list, rows: list, chart: dict) -> Optional[str]:
    """Post-generation validation — reject a panel that can't make an honest chart even if the
    query 'succeeded'. Catches the two real failure modes seen in practice: a single-value
    result (a failed date-bucket collapses 'per year' to one NULL row) and a chart whose
    dimension has <2 distinct real values (or is a boolean flag → a useless true/false split).
    Returns a reason string to skip, or None to keep."""
    if len(rows) < 2:
        return "single-value result (not dashboard-worthy)"
    x = (chart or {}).get("x")
    if x and x in columns:
        xi = columns.index(x)
        seen: set[str] = set()
        for r in rows:
            v = r[xi] if xi < len(r) else None
            if v is None or str(v).strip() == "":
                continue
            seen.add(str(v).strip().lower())
        if len(seen) < 2:
            return f"chart dimension '{x}' has fewer than 2 distinct values"
        if len(seen) <= 2 and seen <= _FLAG_VALUES:
            return f"chart dimension '{x}' is a boolean flag (useless true/false split)"
    # A constant (or all-zero) measure = every bar identical → a meaningless chart
    # (e.g. "AvgDiscount by product" where every value rounds to 0.000000).
    ys = (chart or {}).get("y") or []
    if ys and ys[0] in columns:
        yi = columns.index(ys[0])
        nums: list[float] = []
        for r in rows:
            v = r[yi] if yi < len(r) else None
            if v is None:
                continue
            try:
                nums.append(float(str(v).replace(",", "")))
            except (TypeError, ValueError):
                pass
        if nums and len({round(n, 9) for n in nums}) == 1:
            return f"measure '{ys[0]}' is constant ({nums[0]}) — nothing to compare"
    return None


async def build_dashboard(
    conn_manager,
    connection_id: str,
    goal: str = "",
    max_panels: Optional[int] = None,
) -> AsyncIterator[dict]:
    """Plan analytics for `connection_id`, run each via the DB agent, stream verified panels.

    ``max_panels`` is DYNAMIC: pass an explicit number to force it, or leave it None and the
    count is derived from the user's ``goal`` ("full analysis" → a big board, a focused ask →
    a few), then bounded by how many analytics the DB can actually answer."""
    from app.database_comm.db_agent import (
        DBAgent, DBAgentState, analyze_schema, _build_schema_text,
    )
    n_target = max_panels if (max_panels and max_panels > 0) else _panels_for_goal(goal)

    # ── Schema → planned questions ──────────────────────────────────────────────
    try:
        s0 = DBAgentState(question="", connection_ids=[connection_id])
        s0 = await analyze_schema(s0, conn_manager)
        if not s0.schemas:
            yield {"type": "error", "error": "No schema could be loaded for this connection."}
            return
        schema_text = _build_schema_text(s0.schemas)
    except Exception as e:
        yield {"type": "error", "error": f"Schema analysis failed: {e}"}
        return

    questions = await plan_questions(schema_text, goal, n_target)
    if not questions:
        yield {"type": "error", "error": "Could not plan any analytics for this database."}
        return
    # Show only up to `n_target` planned items as the progress list (we over-plan behind
    # the scenes but stop once enough succeed).
    yield {"type": "plan", "questions": questions[:n_target]}

    # ── Run planned questions → verified panels; stop once we have enough ────────
    agent = DBAgent(conn_manager=conn_manager)
    produced = 0
    for q in questions:
        if produced >= n_target:
            break
        try:
            st = await agent.run(q, [connection_id])
        except Exception as e:
            logger.warning(f"Dashboard panel query failed for '{q}': {e}")
            continue

        res = st.results or {}
        rows = res.get("rows") or []
        chart = res.get("chart") or {}
        cols = res.get("columns") or []
        # Skip panels that produced nothing chartable (write ops, empty, or table-only).
        if st.error or not rows or chart.get("type") in (None, "none"):
            continue
        # Post-generation validation: drop degenerate panels (single value / dead dimension /
        # boolean-flag split) so a failed aggregation never reaches the dashboard.
        weak = _weak_panel(cols, rows, chart)
        if weak:
            logger.info(f"Dashboard: skipping weak panel '{q[:60]}' — {weak}")
            continue

        produced += 1
        yield {
            "type": "panel",
            "panel": {
                "title": q,
                "sql": st.generated_sql,
                "columns": res.get("columns") or [],
                "rows": rows[:_MAX_ROWS_PER_PANEL],
                "row_count": res.get("row_count") or len(rows),
                "chart": chart,
                "answer": st.answer or "",
                "trust": st.trust_report,
            },
        }

    yield {"type": "done", "count": produced}
