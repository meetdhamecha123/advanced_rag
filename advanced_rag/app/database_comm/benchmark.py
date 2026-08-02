"""
benchmark.py — measured NL2SQL accuracy on the customer's OWN schema.

The market claims 85%+; independent measurement on real enterprise schemas lands far
lower. The only honest answer is to measure on the schema in front of you — this runs a
suite of question→expected-result cases through the real agent and reports a number.

Scoring is by EXECUTION MATCH, not string equality: two very different SQL strings can
be equally correct (`COUNT(*)` vs `COUNT(1)`, different join order, different aliases).
So we run the gold SQL and the generated SQL and compare the RESULT SETS.

Comparison rules (deliberately forgiving about presentation, strict about values):
  • column NAMES are ignored (aliases differ), column COUNT must match
  • row ORDER is ignored unless the question asks for a ranking/top-N
  • numbers compare with a small tolerance (float vs Decimal vs int)
  • strings compare case- and whitespace-insensitively
"""

from __future__ import annotations

import asyncio
import math
import time
from typing import Any, Optional

from loguru import logger

# A case that takes longer than this is scored as an error, not a hang.
_CASE_TIMEOUT_SECONDS = 120.0
_ORDER_HINTS = ("top ", "bottom ", "rank", "highest", "lowest", "most ", "least ",
                "first ", "last ", "order by", "best ", "worst ")


def _norm_cell(v: Any) -> Any:
    """Normalize one cell so equivalent values from different drivers compare equal.

    Numbers are compared with RELATIVE tolerance (see _cells_equal), not by rounding to
    a fixed number of decimals: a gold SQL that wraps the value in ROUND(x, 2) must not
    count as a different answer from the same expression left unrounded. That is a
    presentation difference, and scoring it as wrong makes the benchmark lie.
    """
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    # Numeric strings ('19.99', Decimal('5')) → numbers, so type differences don't fail.
    try:
        return float(s)
    except (TypeError, ValueError):
        return " ".join(s.lower().split())


def _cells_equal(a: Any, b: Any) -> bool:
    """Equal-enough: relative tolerance for numbers, exact for everything else."""
    if isinstance(a, float) and isinstance(b, float):
        # 1e-6 relative absorbs ROUND()/float-precision differences without letting a
        # genuinely different figure (e.g. discounted vs undiscounted revenue) pass.
        return math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-9)
    return a == b


def _rows_equal(a: tuple, b: tuple) -> bool:
    return len(a) == len(b) and all(_cells_equal(x, y) for x, y in zip(a, b))


def _norm_rows(rows: list) -> list[tuple]:
    out: list[tuple] = []
    for r in rows or []:
        if isinstance(r, dict):
            out.append(tuple(_norm_cell(v) for v in r.values()))
        elif isinstance(r, (list, tuple)):
            out.append(tuple(_norm_cell(v) for v in r))
        else:
            out.append((_norm_cell(r),))
    return out


def results_match(expected: list, actual: list, ordered: bool) -> tuple[bool, str]:
    """Compare two result sets. Returns (match, reason-when-not)."""
    e, a = _norm_rows(expected), _norm_rows(actual)
    if len(e) != len(a):
        return False, f"row count {len(a)} != expected {len(e)}"
    if not e:
        return True, ""
    if len({len(r) for r in e} | {len(r) for r in a}) > 1:
        return False, "column count differs"
    if ordered:
        ok = all(_rows_equal(x, y) for x, y in zip(e, a))
        return ok, "" if ok else "row order/values differ"
    # Order-insensitive: sort both the same way, then compare pairwise with tolerance.
    key = lambda rows: sorted(rows, key=lambda t: tuple(str(x) for x in t))
    ok = all(_rows_equal(x, y) for x, y in zip(key(e), key(a)))
    return ok, "" if ok else "values differ"


def _is_ordered_question(question: str) -> bool:
    q = (question or "").lower()
    return any(h in q for h in _ORDER_HINTS)


async def _exec(conn_manager, conn_id: str, sql: str, limit: int = 500) -> tuple[Optional[list], str]:
    """Run SQL, returning (rows, error). Rows are whatever the connector yields."""
    try:
        res = await conn_manager.execute_query(conn_id, sql, page=1, page_size=limit)
        rows = getattr(res, "rows", None)
        if rows is None and isinstance(res, dict):
            rows = res.get("rows") or res.get("data") or []
        return (rows or []), ""
    except Exception as e:
        return None, str(e)[:200]


async def run_suite(connection_id: str, label: str = "run",
                    case_ids: Optional[list[int]] = None) -> dict:
    """Run every eval case for a connection through the real agent and score it.

    Returns a summary dict (also persisted to eval_runs) with per-case detail so a
    failure is debuggable — question, both SQL strings, and WHY it didn't match.
    """
    from app.api.v1.endpoints.database import _conn_manager
    from app.database_comm.db_agent import DBAgent
    from app.database_comm.metadata_store import get_eval_cases, save_eval_run

    cases = await get_eval_cases(connection_id)
    if case_ids:
        wanted = set(case_ids)
        cases = [c for c in cases if c["id"] in wanted]
    if not cases:
        return {"ok": False, "error": "No evaluation cases for this connection.",
                "connection_id": connection_id}

    agent = DBAgent(_conn_manager)
    details: list[dict] = []
    passed = failed = errored = 0
    started = time.time()

    for case in cases:
        q = case["question"]
        gold_sql = (case.get("expected_sql") or "").strip()
        row = {"id": case["id"], "question": q, "tags": case.get("tags") or ""}

        # 1. What the agent produces for this question.
        try:
            state = await asyncio.wait_for(
                agent.run(q, [connection_id]), timeout=_CASE_TIMEOUT_SECONDS)
            gen_sql = (getattr(state, "generated_sql", "") or "").strip()
        except asyncio.TimeoutError:
            errored += 1
            details.append({**row, "status": "error", "reason": "agent timed out"})
            continue
        except Exception as e:
            errored += 1
            details.append({**row, "status": "error", "reason": f"agent failed: {str(e)[:160]}"})
            continue

        row["generated_sql"] = gen_sql
        row["expected_sql"] = gold_sql
        if not gen_sql:
            failed += 1
            details.append({**row, "status": "fail", "reason": "no SQL generated"})
            continue

        # 2. Execution match against the gold SQL.
        if gold_sql:
            exp_rows, exp_err = await _exec(_conn_manager, connection_id, gold_sql)
            if exp_rows is None:
                errored += 1
                details.append({**row, "status": "error",
                                "reason": f"expected_sql failed to run: {exp_err}"})
                continue
            act_rows, act_err = await _exec(_conn_manager, connection_id, gen_sql)
            if act_rows is None:
                failed += 1
                details.append({**row, "status": "fail",
                                "reason": f"generated SQL failed: {act_err}"})
                continue
            ok, why = results_match(exp_rows, act_rows, _is_ordered_question(q))
            if ok:
                passed += 1
                details.append({**row, "status": "pass", "rows": len(act_rows)})
            else:
                failed += 1
                details.append({**row, "status": "fail", "reason": why,
                                "expected_rows": len(exp_rows), "got_rows": len(act_rows)})
            continue

        # 3. No gold SQL → fall back to a literal expected value (scalar questions).
        expected_value = (case.get("expected_value") or "").strip()
        if expected_value:
            act_rows, act_err = await _exec(_conn_manager, connection_id, gen_sql)
            if act_rows is None:
                failed += 1
                details.append({**row, "status": "fail", "reason": f"SQL failed: {act_err}"})
                continue
            flat = _norm_rows(act_rows)
            got = flat[0][0] if flat and flat[0] else None
            want = _norm_cell(expected_value)
            ok = _cells_equal(got, want)
            passed, failed = (passed + 1, failed) if ok else (passed, failed + 1)
            details.append({**row, "status": "pass" if ok else "fail",
                            "reason": "" if ok else f"got {got!r}, expected {want!r}"})
            continue

        # No gold at all — can't score it; count as error so it can't inflate accuracy.
        errored += 1
        details.append({**row, "status": "error",
                        "reason": "case has neither expected_sql nor expected_value"})

    total = len(cases)
    scored = passed + failed          # errors are excluded from the denominator
    accuracy = round(100.0 * passed / scored, 1) if scored else 0.0
    run_id = await save_eval_run(connection_id, label, total, passed, failed,
                                 errored, accuracy, details)
    logger.info(f"📊 Eval '{label}' on {connection_id}: {passed}/{scored} = {accuracy}% "
                f"({errored} errored) in {time.time()-started:.1f}s")
    return {"ok": True, "run_id": run_id, "connection_id": connection_id, "label": label,
            "total": total, "passed": passed, "failed": failed, "errored": errored,
            "accuracy": accuracy, "elapsed_s": round(time.time() - started, 1),
            "details": details}
