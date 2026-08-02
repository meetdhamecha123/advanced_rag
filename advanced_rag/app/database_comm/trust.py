"""
Trust layer — the product's differentiator: catch a wrong or incomplete answer
BEFORE the user acts on it.

After a READ query executes, `build_trust_report` runs a set of INDEPENDENT
verification queries (it does NOT trust the model's generated SQL) and returns a
structured verdict:

    ✅ Verified              — checks passed
    ⚠️ Verified with caveats — something is off but usable (e.g. orphan rows)
    ❌ Don't trust this yet   — a hard contradiction (e.g. two sources disagree)

Checks
  (a) METRIC RESOLUTION — was the business term resolved from the glossary /
      semantic layer, or did the model guess? Guessing → a warning.
  (b) CROSS-SOURCE RECONCILIATION — re-derive a headline number a second,
      independent way (e.g. orders revenue vs Stripe payments) and compare.
      Disagreement beyond tolerance → a FAIL with both numbers.
  (c) COMPLETENESS / FAN-OUT — the silent NL2SQL killers: orphan rows that a JOIN
      silently drops, join fan-out that inflates a SUM. Reports the count, the
      dollar impact, and the exact offending rows for a "Show the rows" drill-down.

Every check runs its own SQL through DuckDB federation, so it works across the
messy multi-source data the mid-market actually has (SQLite + MySQL + CSV + …).

The verification rules per metric live in a small semantic-layer spec (see
`get_spec` / `save_spec`) — the accumulating trust rules are the moat.

Contract: NEVER raises. Any failure degrades to a skipped check or `None`, so the
trust layer can never break the query path.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from loguru import logger

# Where per-connection verification specs live (relative to CWD, like metadata_store).
_SPEC_DIR = Path("storage/trust_specs")

# Metric-like words that, when used without a glossary definition, mean the model
# is GUESSING the business logic — worth flagging.
_METRIC_WORDS = re.compile(
    r"\b(profit|revenue|margin|churn|arpu|ltv|cac|gross|net|ebitda|"
    r"conversion|retention|mrr|arr|cogs|turnover)\b",
    re.I,
)


# ── Verification spec store (the semantic-layer trust rules) ──────────────────

def _spec_path(connection_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(connection_id))
    return _SPEC_DIR / f"{safe}.json"


def get_spec(connection_id: str) -> dict:
    """Load one connection's verification spec ({'metrics': {...}}); {} if none."""
    try:
        p = _spec_path(connection_id)
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8")) or {}
    except Exception as e:
        logger.debug(f"trust spec load failed for {connection_id}: {e}")
    return {}


def save_spec(connection_id: str, spec: dict) -> None:
    """Persist a connection's verification spec."""
    _SPEC_DIR.mkdir(parents=True, exist_ok=True)
    _spec_path(connection_id).write_text(json.dumps(spec, indent=2), encoding="utf-8")


def _load_metrics(connection_ids: list[str]) -> dict[str, dict]:
    """Merge the metric verification specs across the selected connections.

    Two sources, deliberately unified so there is ONE notion of "a certified metric":
      1. the JSON verification spec (storage/trust_specs/*.json) — the original store
      2. certified_metrics in metadata.db — the governed semantic layer the user edits
    (2) wins on a name collision, since it's the curated, user-owned definition.
    """
    metrics: dict[str, dict] = {}
    for cid in connection_ids or []:
        for name, m in (get_spec(cid).get("metrics") or {}).items():
            metrics[str(name).lower()] = m

    # Overlay the certified metrics table (sync read — this runs inside a thread-safe
    # sqlite call and keeps _load_metrics synchronous for its existing callers).
    try:
        import sqlite3
        with sqlite3.connect("storage/metadata.db") as conn:
            conn.row_factory = sqlite3.Row
            qs = ",".join("?" for _ in (connection_ids or [])) or "''"
            rows = conn.execute(
                f"SELECT * FROM certified_metrics WHERE connection_id IN ({qs})",
                tuple(connection_ids or [])).fetchall()
        for r in rows:
            d = dict(r)
            metrics[str(d["name"]).lower()] = {
                "expr": d.get("sql_expr"),
                "sql_expr": d.get("sql_expr"),
                "filters": d.get("filters"),
                "joins": d.get("joins"),
                "base_table": d.get("base_table"),
                "grain": d.get("grain"),
                "synonyms": [s.strip() for s in (d.get("synonyms") or "").split(",") if s.strip()],
                "description": d.get("description"),
                "certified": True,
            }
    except Exception as e:
        logger.debug(f"certified_metrics overlay skipped: {e}")
    return metrics


# ── Data model ────────────────────────────────────────────────────────────────

@dataclass
class TrustCheck:
    name: str
    status: str            # "pass" | "warn" | "fail"
    reason: str
    rows: Optional[dict] = None   # {"columns": [...], "rows": [[...]]}
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = {"name": self.name, "status": self.status, "reason": self.reason}
        if self.rows:
            d["rows"] = self.rows
        if self.meta:
            d["meta"] = self.meta
        return d


_VERDICT = {
    "verified": ("verified", "✅ Verified"),
    "caveats": ("caveats", "⚠️ Verified with caveats"),
    "distrust": ("distrust", "❌ Don't trust this yet"),
}


@dataclass
class TrustReport:
    verdict: str
    headline: str
    checks: list[TrustCheck] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    reconciliation: Optional[dict] = None

    def to_dict(self) -> dict:
        return {
            "verdict": self.verdict,
            "headline": self.headline,
            "checks": [c.to_dict() for c in self.checks],
            "caveats": self.caveats,
            "reconciliation": self.reconciliation,
        }


# ── Helpers ───────────────────────────────────────────────────────────────────

def _num(v: Any) -> Optional[float]:
    """Coerce a scalar cell to float, else None."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def _scalar(result) -> Optional[float]:
    """First cell of a QueryResult as a float, else None."""
    rows = getattr(result, "rows", None)
    if rows and rows[0]:
        return _num(rows[0][0])
    return None


def _fmt_money(v: Optional[float]) -> str:
    if v is None:
        return "—"
    return f"${v:,.2f}" if abs(v - round(v)) > 1e-9 else f"${v:,.0f}"


def _combine(checks: list[TrustCheck]) -> tuple[str, str]:
    """worst status wins → (verdict_key, headline)."""
    if any(c.status == "fail" for c in checks):
        key = "distrust"
    elif any(c.status == "warn" for c in checks):
        key = "caveats"
    else:
        key = "verified"
    # Headline = the most severe check's reason (fail > warn > first pass).
    worst = (next((c for c in checks if c.status == "fail"), None)
             or next((c for c in checks if c.status == "warn"), None)
             or (checks[0] if checks else None))
    verdict, label = _VERDICT[key]
    headline = f"{label} — {worst.reason}" if worst else label
    return verdict, headline


# ── Structural heuristics (Tier 0 — always available, no queries) ─────────────

def _structural_checks(sql: str, results) -> list[TrustCheck]:
    """Cheap, deterministic red flags read straight off the SQL + result shape.
    These need no extra queries, so they apply to every read (even single-source)."""
    low = (sql or "").lower()
    out: list[TrustCheck] = []

    has_join = re.search(r"\bjoin\b", low) is not None
    has_agg = re.search(r"\b(sum|avg|count|min|max)\s*\(", low) is not None
    if has_join and has_agg:
        out.append(TrustCheck(
            "join_grain", "warn",
            "An aggregate is computed over a JOIN — a fan-out (row duplication) can silently inflate the total.",
        ))

    rows = results.get("rows") if isinstance(results, dict) else None
    if isinstance(rows, list) and len(rows) == 0 and "where" in low:
        out.append(TrustCheck(
            "empty_result", "warn",
            "The filtered query returned 0 rows — the filter value may not match how the data is stored.",
        ))
    return out


# ── Semantic-layer verification (Tier 1 — runs real queries) ──────────────────

def _match_metric(question: str, metrics: dict[str, dict]) -> Optional[tuple[str, dict]]:
    """Find the spec metric whose name appears in the question (longest first)."""
    q = (question or "").lower()
    for name in sorted(metrics, key=len, reverse=True):
        if re.search(rf"\b{re.escape(name)}\b", q):
            return name, metrics[name]
    return None


def _resolve_sql(sql: str, alias_map: dict[str, str]) -> Optional[str]:
    """Substitute {source} placeholders with the live federation alias.
    Returns None if any placeholder can't be resolved (metric un-verifiable now)."""
    missing: list[str] = []

    def sub(m: re.Match) -> str:
        key = m.group(1)
        if key in alias_map:
            return alias_map[key]
        missing.append(key)
        return m.group(0)

    out = re.sub(r"\{(\w+)\}", sub, sql or "")
    return None if missing else out


async def _metric_checks(
    metric_name: str, spec: dict, alias_map: dict[str, str], run,
) -> list[TrustCheck]:
    """Reconciliation + completeness for a matched metric. Each probe is isolated:
    one failing/unrunnable probe never blocks the others."""
    checks: list[TrustCheck] = []

    # (b) Cross-source reconciliation.
    rec = spec.get("reconcile")
    if isinstance(rec, dict):
        try:
            check = await _reconcile(rec, alias_map, run)
            if check:
                checks.append(check)
        except Exception as e:
            logger.debug(f"reconcile probe failed for {metric_name}: {e}")

    # (c) Completeness / orphan probes.
    for comp in (spec.get("completeness") or []):
        try:
            check = await _completeness(comp, alias_map, run)
            if check:
                checks.append(check)
        except Exception as e:
            logger.debug(f"completeness probe failed for {metric_name}: {e}")

    return checks


async def _reconcile(rec: dict, alias_map: dict[str, str], run) -> Optional[TrustCheck]:
    primary = rec.get("primary") or {}
    secondary = rec.get("secondary") or {}
    p_sql = _resolve_sql(primary.get("sql", ""), alias_map)
    s_sql = _resolve_sql(secondary.get("sql", ""), alias_map)
    if not p_sql or not s_sql:
        return None
    tol = float(rec.get("tolerance_pct", 1.0))
    label = rec.get("label", "cross-source reconciliation")
    p_label = primary.get("label", "primary")
    s_label = secondary.get("label", "secondary")

    a = _scalar(await run(p_sql))
    b = _scalar(await run(s_sql))
    if a is None or b is None:
        return None

    denom = max(abs(a), abs(b), 1e-9)
    diff_pct = abs(a - b) / denom * 100.0
    meta = {
        "primary_label": p_label, "primary_value": a,
        "secondary_label": s_label, "secondary_value": b,
        "diff_pct": round(diff_pct, 2), "tolerance_pct": tol,
    }
    if diff_pct <= tol:
        return TrustCheck(
            "reconciliation", "pass",
            f"Cross-checked {label}: {p_label} ({_fmt_money(a)}) matches {s_label} "
            f"({_fmt_money(b)}) within {diff_pct:.1f}%.",
            meta=meta,
        )
    return TrustCheck(
        "reconciliation", "fail",
        f"{p_label} ({_fmt_money(a)}) and {s_label} ({_fmt_money(b)}) disagree by "
        f"{diff_pct:.1f}% (> {tol:.1f}% tolerance) — the number can't be trusted until this is reconciled.",
        meta=meta,
    )


async def _completeness(comp: dict, alias_map: dict[str, str], run) -> Optional[TrustCheck]:
    rows_sql = _resolve_sql(comp.get("rows_sql", ""), alias_map)
    if not rows_sql:
        return None
    label = comp.get("label", "records missing a match")

    res = await run(rows_sql)
    cols = list(getattr(res, "columns", []) or [])
    data = [list(r) for r in (getattr(res, "rows", []) or [])]
    n = getattr(res, "total_rows", None)
    if n is None:
        n = len(data)

    if not data and not n:
        return TrustCheck(
            "completeness", "pass",
            f"No {label} — every record joined cleanly.",
        )

    total = None
    if comp.get("total_sql"):
        t_sql = _resolve_sql(comp["total_sql"], alias_map)
        if t_sql:
            total = _scalar(await run(t_sql))
    impact = None
    if comp.get("impact_sql"):
        i_sql = _resolve_sql(comp["impact_sql"], alias_map)
        if i_sql:
            impact = _scalar(await run(i_sql))

    count = int(n)
    of_total = f" of {int(total):,}" if total else ""
    impact_txt = f" — up to {_fmt_money(impact)} off" if impact else ""
    reason = f"{count}{of_total} {label}{impact_txt}."
    return TrustCheck(
        "completeness", "warn", reason,
        rows={"columns": cols, "rows": data[:50]},
        meta={"count": count, "total": total, "impact": impact},
    )


# ── Metric resolution (Tier 1 — no queries) ───────────────────────────────────

def _resolution_check(
    question: str, glossary_terms: dict, spec_metrics: dict, matched: Optional[str],
) -> Optional[TrustCheck]:
    """Did we resolve the business term from the semantic layer, or guess?"""
    if matched:
        return TrustCheck(
            "metric_resolution", "pass",
            f"Resolved '{matched}' from your semantic layer (business glossary) — "
            f"not guessed from the schema.",
        )
    m = _METRIC_WORDS.search(question or "")
    if m:
        term = m.group(0).lower()
        known = {k.lower() for k in (glossary_terms or {})} | set(spec_metrics or {})
        if term not in known:
            return TrustCheck(
                "metric_resolution", "warn",
                f"'{term}' isn't defined in your glossary — I inferred it from the "
                f"schema. Add a definition so this metric always compiles the same way.",
            )
    return None


# ── Federated executor over the selected connections ──────────────────────────

async def _build_executor(state, conn_manager):
    """Return (run, alias_map). `run(sql)` executes a read across all selected
    connections in one DuckDB session; `alias_map` maps connection_id → live alias.
    Reuses the request's federation specs when present, else builds them."""
    specs = list(getattr(state, "federation_specs", []) or [])
    if not specs:
        specs = await conn_manager.get_federation_specs(state.connection_ids)
    alias_map = {sp.get("connection_id"): sp.get("alias") for sp in specs if sp.get("alias")}

    async def run(sql: str):
        return await conn_manager.execute_federated_query(specs=specs, sql=sql, page=1, page_size=200)

    return run, alias_map


def _metric_alias_map(spec: dict, conn_alias_map: dict[str, str]) -> dict[str, str]:
    """Turn a metric's {source_name: connection_id} map into {source_name: live_alias}."""
    out: dict[str, str] = {}
    for source_name, cid in (spec.get("aliases") or {}).items():
        alias = conn_alias_map.get(cid)
        if alias:
            out[source_name] = alias
    return out


# ── Public entry point ────────────────────────────────────────────────────────

async def build_trust_report(state, conn_manager) -> Optional[dict]:
    """Build the TrustReport for a completed READ. Returns a serialized dict, or
    None when there's nothing to verify. Never raises."""
    try:
        results = getattr(state, "results", None)
        sql = getattr(state, "generated_sql", "") or ""
        if not isinstance(results, dict) or results.get("is_write"):
            return None

        # Glossary (for the resolution check).
        glossary_terms: dict = {}
        try:
            from app.database_comm.metadata_store import get_glossary
            for cid in (state.connection_ids or []):
                glossary_terms.update(await get_glossary(cid) or {})
        except Exception as e:
            logger.debug(f"trust: glossary load skipped: {e}")

        metrics = _load_metrics(state.connection_ids or [])
        matched = _match_metric(state.question, metrics)

        checks: list[TrustCheck] = []

        # (a) Metric resolution.
        res_check = _resolution_check(
            state.question, glossary_terms, metrics, matched[0] if matched else None)
        if res_check:
            checks.append(res_check)

        # (b) + (c) Semantic-layer probes (only when a metric spec matched).
        if matched:
            try:
                run, conn_alias_map = await _build_executor(state, conn_manager)
                alias_map = _metric_alias_map(matched[1], conn_alias_map)
                checks.extend(await _metric_checks(matched[0], matched[1], alias_map, run))
            except Exception as e:
                logger.debug(f"trust: metric probes skipped: {e}")

        # (0) Structural heuristics — but if we already ran real completeness probes,
        # the generic fan-out warning is redundant noise, so drop it.
        ran_completeness = any(c.name == "completeness" for c in checks)
        for c in _structural_checks(sql, results):
            if ran_completeness and c.name == "join_grain":
                continue
            checks.append(c)

        if not checks:
            return None

        verdict, headline = _combine(checks)
        caveats = [c.reason for c in checks if c.status in ("warn", "fail")]
        reconciliation = next(
            (c.meta for c in checks if c.name == "reconciliation" and c.meta), None)

        return TrustReport(
            verdict=verdict, headline=headline, checks=checks,
            caveats=caveats, reconciliation=reconciliation,
        ).to_dict()
    except Exception as e:
        logger.warning(f"build_trust_report failed (skipping): {e}")
        return None
