"""
charts.py
=========
Dynamic chart recommendation for NL-to-SQL query results (F4).

The DB agent returns `columns` + `rows` (list[list]) + the SQL + the operation class.
This module inspects the *shape* of that result (column count, per-column type, row
count) and the user's question, then returns a small JSON "chart spec" describing how
the frontend should visualise it.

Design contract — `recommend_chart` MUST NEVER raise:
  * Every branch is wrapped; any unexpected input degrades to a {"type": "table"} spec.
  * The spec contains only column NAMES and light metadata, never the data values, so
    the payload stays tiny and the frontend renders straight from the rows it already has.

Spec schema (all keys always present):
  {
    "type":    "bar"|"line"|"area"|"pie"|"doughnut"|"scatter"|"histogram"|"kpi"|"table"|"none",
    "x":       <column name or None>,        # category / time / first numeric (scatter)
    "y":       [<numeric column>, ...],       # one or more measures
    "series":  <categorical column or None>,  # grouping (grouped bar)
    "title":   <str>,
    "reason":  <str>,                         # why this chart was chosen (tooltips/debug)
    "options": [<type>, ...],                 # alternative chart types the UI may offer
    "hide_table": <bool>,                     # UI shows ONLY the chart when True
    "warnings": [<str>, ...],                 # chart-critic notes (why a type was changed)
    "critic":   <str>,                        # final one-line critic verdict
  }

Two-stage design — a *selection policy* proposes a chart from the data shape + the
question, then a *chart-critic* (`_critique`) audits that proposal against "is this
visual actually honest & readable?" rules and downgrades misleading picks (a line over
unordered categories, a pie of negative/long-tailed data, a KPI over many rows, an
identifier charted as a measure) to a truthful alternative — recording WHY in `warnings`.

"none" means "do not draw a chart" (e.g. a write operation, or no rows). The frontend
falls back to the data table for "none"/"table".

Ported and trimmed from `Test_db_comm/charts.py`: the exotic 3D / ECharts-GL / geo chart
family was dropped to the set the frontend actually renders.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

# How many rows we sample for type inference (full result is still charted client-side).
_SAMPLE = 200
# Small-category threshold below which a pie/doughnut reads better than a bar.
_PIE_MAX_SLICES = 8

# The only chart types the frontend can render. Keep this in sync with ChartView.tsx.
_ALL_TYPES = ["bar", "line", "area", "pie", "doughnut", "scatter", "histogram", "kpi", "table"]

# Question keywords -> explicit chart type. Order matters (first hit wins); more specific
# multi-word phrases are checked before short ambiguous tokens.
_EXPLICIT_KEYWORDS: list[tuple[tuple[str, ...], str]] = [
    (("doughnut", "donut"), "doughnut"),
    (("pie chart", "pie"), "pie"),
    (("histogram", "distribution"), "histogram"),
    (("scatter", "correlation"), "scatter"),
    (("area chart", "area graph", "stacked area"), "area"),
    (("line chart", "line graph", "trend", "over time", "time series", "timeseries"), "line"),
    (("bar chart", "bar graph", "column chart", "bar ", "column "), "bar"),
    (("gauge", "scorecard", "kpi", "single number", "metric card", "big number"), "kpi"),
    (("as a table", "in a table", "raw data", "data grid", "just the table"), "table"),
]


# --------------------------------------------------------------------------- type probes
def _to_number(v: Any) -> Optional[float]:
    """Return v as float if it is genuinely numeric, else None. Booleans are NOT numbers."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, Decimal):
        try:
            return float(v)
        except (InvalidOperation, ValueError):
            return None
    if isinstance(v, str):
        s = v.strip().replace(",", "")
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            return None
    return None


def _is_number(v: Any) -> bool:
    return _to_number(v) is not None


_DATE_FORMATS = (
    "%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%m/%d/%Y", "%d/%m/%Y",
    "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m", "%Y%m%d",
)


def _is_temporal(v: Any) -> bool:
    if isinstance(v, (datetime, date)):
        return True
    if isinstance(v, str):
        s = v.strip()
        if len(s) < 6 or len(s) > 40:
            return False
        # Pure numbers (e.g. "2024", "12345") are not dates for our purposes.
        if _to_number(s) is not None and "-" not in s and "/" not in s and ":" not in s:
            return False
        for fmt in _DATE_FORMATS:
            try:
                datetime.strptime(s, fmt)
                return True
            except ValueError:
                continue
        try:
            datetime.fromisoformat(s)
            return True
        except (ValueError, TypeError):
            return False
    return False


def _looks_like_id(name: str) -> bool:
    """Numeric columns that are really identifiers shouldn't be charted as measures.
    Catches snake_case (`customer_id`), camelCase (`CustomerId`), and plain `id`."""
    n = (name or "").strip().lower()
    return (n == "id" or n.endswith("_id") or n.endswith(" id") or n.endswith("id_")
            or (len(n) >= 3 and n.endswith("id")))


# Time-period tokens. A column named Year / YearMonth / Month / Quarter … is an ORDERED
# TIME DIMENSION, not a measure — even when its values are integers (2012, 201207). Without
# this it gets summed ("Total Year 24.2k") and charted as scatter/histogram nonsense.
_PERIOD_TOKENS = ("yearmonth", "year", "month", "quarter", "qtr", "week", "period", "fiscal")


def _looks_like_period(name: str) -> bool:
    n = (name or "").strip().lower()
    if any(tok in n for tok in _PERIOD_TOKENS):
        return True
    return n == "date" or n.endswith("date") or n.endswith("_date")


# Boolean / flag columns (is_highest, has_paid, active flag, 0/1, true/false) are NOT a
# meaningful chart dimension: grouping a measure by a true/false flag yields a useless 2-bar
# chart (one value ≈100%). Detect them by NAME or a strictly-boolean value set and keep them
# off the axes — they still appear in the data table.
_BOOL_VALUES = {"true", "false", "0", "1", "yes", "no", "t", "f"}


def _looks_like_flag_name(name: str) -> bool:
    n = (name or "").strip().lower()
    return (
        n.startswith(("is_", "has_", "was_", "are_", "had_", "does_", "did_",
                      "can_", "should_", "will_"))
        or n.endswith("_flag") or n.startswith("flag_") or n == "flag"
        or n == "is_highest" or n.endswith("_bool") or n.endswith("_yn")
    )


def _is_flag_col(rows: list[dict], col: str) -> bool:
    if _looks_like_flag_name(col):
        return True
    seen: set[str] = set()
    for r in rows:
        v = r.get(col)
        if v is None or str(v) == "":
            continue
        seen.add(str(v).strip().lower())
        if len(seen) > 2:
            return False
    return 1 <= len(seen) <= 2 and all(v in _BOOL_VALUES for v in seen)


def _classify_columns(rows: list[dict], columns: list[str]) -> dict[str, str]:
    """Map each column to 'numeric' | 'temporal' | 'categorical' | 'empty'."""
    types: dict[str, str] = {}
    sample = rows[:_SAMPLE]
    for col in columns:
        vals = [r.get(col) for r in sample if r.get(col) is not None]
        if not vals:
            types[col] = "empty"
        elif _looks_like_period(col):
            # Year/Month/Quarter/… → an ordered time axis (line chart), never a measure.
            types[col] = "temporal"
        elif all(_is_number(v) for v in vals):
            # Demote identifier-like numeric columns (by NAME) to categorical so they're
            # never charted as a measure. The name check catches id / _id / CustomerId;
            # we deliberately do NOT use value-uniqueness (it wrongly demotes real
            # measures like record_count when the result has few rows).
            types[col] = "categorical" if _looks_like_id(col) else "numeric"
        elif all(_is_temporal(v) for v in vals):
            types[col] = "temporal"
        else:
            types[col] = "categorical"
    return types


# --------------------------------------------------------------------------- spec builder
def _spec(
    type_: str,
    *,
    x: Optional[str] = None,
    y: Optional[list[str]] = None,
    series: Optional[str] = None,
    title: str = "",
    reason: str = "",
    options: Optional[list[str]] = None,
    hide_table: bool = False,
) -> dict:
    return {
        "type": type_,
        "x": x,
        "y": list(y or []),
        "series": series,
        "title": title,
        "reason": reason,
        "options": options or [],
        # When True the UI shows ONLY the chart (no data table) — set when the user
        # explicitly asked for a chart/graph and a real visual could be produced.
        "hide_table": hide_table,
        # Filled in by the chart-critic (`_critique`); always present so the schema is stable.
        "warnings": [],
        "critic": "",
    }


def _title_from_question(question: str) -> str:
    q = (question or "").strip().rstrip("?.! ")
    return (q[:80] + "…") if len(q) > 80 else q


def _detect_explicit(question: str) -> Optional[str]:
    q = (question or "").lower()
    for needles, chart in _EXPLICIT_KEYWORDS:
        if any(n in q for n in needles):
            return chart
    return None


# Words that signal a genuine part-to-whole question — the ONLY case where an auto pie
# beats a bar. Without one of these, comparison-of-magnitudes reads better as a bar.
_PROPORTION_WORDS = (
    "share", "proportion", "percentage", "percent", "%", "breakdown", "composition",
    "split", "makeup", "make up", "of total", "ratio", "part of", "distribution of",
    "how much of", "contribution",
)


def _wants_proportion(question: str) -> bool:
    q = (question or "").lower()
    return any(w in q for w in _PROPORTION_WORDS)


# Generic visualisation verbs/nouns that signal "I want a chart" without naming a type.
_VIZ_WORDS = ("chart", "graph", "plot", "visuali", "diagram", "visual")
# Phrases that explicitly ask for the raw table — these override chart-only intent.
_TABLE_WORDS = ("as a table", "in a table", "raw data", "data grid", "just the table", "as table")


def _wants_chart_only(question: str, explicit: Optional[str]) -> bool:
    """True when the user asked for a visualisation (named type or generic 'chart'/'graph')."""
    q = (question or "").lower()
    if any(t in q for t in _TABLE_WORDS):
        return False
    if explicit and explicit != "table":
        return True
    return any(w in q for w in _VIZ_WORDS)


def _options_for(cats, nums, times, n_rows) -> list[str]:
    """Alternative chart types the UI may offer as toggle buttons for this result."""
    opts: list[str] = []
    if (cats or times) and nums:
        opts += ["bar", "line", "area"]
    if cats and len(nums) >= 1 and 1 < n_rows <= 50:
        opts += ["pie", "doughnut"]
    if len(nums) >= 2:
        opts.append("scatter")
    if n_rows == 1 and nums:
        opts.append("kpi")
    if nums:
        opts.append("histogram")
    opts.append("table")
    # de-dupe, preserve order
    seen, out = set(), []
    for o in opts:
        if o not in seen:
            seen.add(o)
            out.append(o)
    return out


def _build_explicit(kind, cats, times, nums, n_rows) -> Optional[dict]:
    """Try to satisfy an explicitly requested chart type; return None if infeasible."""
    cat = cats[0] if cats else None
    tim = times[0] if times else None
    label_axis = cat or tim

    if kind in ("pie", "doughnut"):
        if label_axis and nums:
            return _spec(kind, x=label_axis, y=[nums[0]], reason="requested")
        return None
    if kind in ("line", "area"):
        axis = tim or cat
        if axis and nums:
            return _spec(kind, x=axis, y=nums, reason="requested")
        return None
    if kind == "bar":
        if label_axis and nums:
            return _spec("bar", x=label_axis, y=nums, reason="requested")
        return None
    if kind == "scatter":
        if len(nums) >= 2:
            return _spec("scatter", x=nums[0], y=[nums[1]], reason="requested")
        return None
    if kind == "histogram":
        if nums:
            return _spec("histogram", x=nums[0], y=[nums[0]], reason="requested")
        return None
    if kind == "kpi":
        if nums:
            return _spec("kpi", y=nums, reason="requested")
        return None
    if kind == "table":
        return _spec("table", reason="requested")
    return None


def _build_auto(question, cats, times, nums, n_rows) -> dict:
    """Heuristic data-shape -> chart selection (the core selection policy).

    Policy note: a bar is the default for categorical comparison. A pie is auto-chosen
    ONLY for a genuine part-to-whole question (see `_wants_proportion`) with few slices —
    otherwise a pie of arbitrary categories is a classic misleading default.
    """
    cat = cats[0] if cats else None
    tim = times[0] if times else None

    # Single-row numeric result -> KPI scorecard(s).
    if n_rows == 1 and nums and not cats and not times:
        return _spec("kpi", y=nums, reason="single-row metric")

    # Time series -> line (multiple measures become multiple series).
    if tim and nums:
        return _spec("line", x=tim, y=nums, reason="temporal x-axis with measure(s)")

    # Exactly one category + measure(s).
    if len(cats) == 1 and nums and not times:
        if (len(nums) == 1 and 1 < n_rows <= _PIE_MAX_SLICES
                and _wants_proportion(question)):
            return _spec("pie", x=cat, y=[nums[0]], reason="part-to-whole, few categories")
        return _spec("bar", x=cat, y=nums, reason="categorical comparison")

    # Two categories + a measure -> grouped bar.
    if len(cats) >= 2 and nums:
        return _spec("bar", x=cats[0], series=cats[1], y=[nums[0]],
                     reason="two categories grouped by a measure")

    # Two or more pure numerics -> scatter.
    if len(nums) >= 2 and not cats and not times:
        return _spec("scatter", x=nums[0], y=[nums[1]], reason="two numeric measures")

    # One numeric column over many rows -> distribution.
    if len(nums) == 1 and not cats and not times and n_rows > 1:
        return _spec("histogram", x=nums[0], y=[nums[0]], reason="numeric distribution")

    # No clean numeric measure, but we DO have categories → a count-per-category bar
    # is far more useful than a raw table (what Power BI/Tableau auto-suggest). The
    # frontend aggregates (COUNT rows per the best low-cardinality category) — we send
    # an empty `y` to signal "count", and it picks the ideal grouping column itself.
    if cats and n_rows > 1:
        return _spec("bar", x=cats[0], y=[], reason="count of rows per category")

    # Anything else -> table is always safe.
    return _spec("table", reason="no better visual fit")


# --------------------------------------------------------------------------- chart-critic
def _num_values(rows: list[dict], col: Optional[str]) -> list[float]:
    """Every genuinely-numeric value in a column (nulls/blanks skipped)."""
    if not col:
        return []
    out: list[float] = []
    for r in rows:
        n = _to_number(r.get(col))
        if n is not None:
            out.append(n)
    return out


def _distinct(rows: list[dict], col: Optional[str]) -> int:
    """Distinct non-null values in a column (used to gauge pie/bar cardinality)."""
    if not col:
        return 0
    return len({str(r.get(col)) for r in rows if r.get(col) is not None})


def _critique(
    spec: dict, question: str, cats: list[str], times: list[str], nums: list[str],
    n_rows: int, rows: list[dict], types: dict[str, str],
) -> dict:
    """Chart-critic: audit a proposed spec and repair misleading visuals in place.

    Every rule downgrades to a MORE honest chart (never a fancier one) and records a
    plain-English reason in `spec['warnings']`, so the UI can explain the deviation.
    Never raises — a bad rule degrades to leaving the spec unchanged.
    """
    try:
        t = spec.get("type")
        x = spec.get("x")
        ys = list(spec.get("y") or [])
        warnings: list[str] = []

        # 1) An identifier leaked into the measures. Charting an ID as a value is
        #    meaningless — strip it. If nothing numeric remains, fall to count/table.
        if t in ("bar", "line", "area", "pie", "doughnut", "kpi"):
            real = [y for y in ys if not _looks_like_id(y)]
            if real != ys:
                warnings.append("Ignored an ID column that isn't a real measure.")
                ys = real
                spec["y"] = ys

        # 2) Pie/doughnut = part-to-whole. Only honest with a non-negative measure and
        #    few slices. Negatives can't be a share of a whole; a long tail is unreadable.
        if t in ("pie", "doughnut"):
            vals = _num_values(rows, ys[0] if ys else None)
            if any(v < 0 for v in vals):
                warnings.append("A pie can't show negative values — used a bar chart instead.")
                t = "bar"
            elif _distinct(rows, x) > 12:
                warnings.append(
                    f"{_distinct(rows, x)} categories is too many for a readable pie — used a bar chart.")
                t = "bar"

        # 3) Line/area imply an ordered continuum. Connecting unordered categories draws a
        #    trend that doesn't exist. Only temporal (or numeric-ordinal) x earns a line.
        if t in ("line", "area") and x is not None:
            if types.get(x) != "temporal" and x not in nums:
                warnings.append(
                    "A line over unordered categories implies a trend that isn't there — used a bar chart.")
                t = "bar"

        # 4) Scatter needs two distinct numeric axes and enough points to reveal a shape.
        if t == "scatter":
            same_axis = bool(x and ys and x == ys[0])
            if len(nums) < 2 or n_rows < 3 or same_axis:
                warnings.append("Too few numeric points for a meaningful scatter — showing the table.")
                t = "table"

        # 5) A KPI shows ONE row's numbers. Over many rows it silently hides all but the
        #    first — downgrade to a bar (if there's a category) or the table.
        if t == "kpi" and n_rows > 1:
            if cats and ys:
                warnings.append("A single-number KPI can't represent many rows — used a bar chart.")
                t, x = "bar", cats[0]
            else:
                warnings.append("A single-number KPI can't represent many rows — showing the table.")
                t = "table"

        # 5b) A SINGLE row can't be a bar/line/pie (one point is not a trend or comparison,
        #     and a NULL date-bucket extraction collapses to exactly this). Show a KPI instead.
        if t in ("bar", "line", "area", "pie", "doughnut") and n_rows == 1:
            if ys:
                warnings.append("Only one row — a scorecard reads better than a one-point chart.")
                t = "kpi"
            else:
                t = "table"

        # 6) A lone numeric row reads best as a KPI scorecard, not a one-bar chart.
        if t == "bar" and n_rows == 1 and ys and not cats and not times:
            t = "kpi"

        # 7) A constant measure has no variation to show — keep the chart but say so.
        if t in ("bar", "line", "area", "pie", "doughnut") and ys:
            vals = _num_values(rows, ys[0])
            if len(vals) > 1 and len(set(vals)) == 1:
                warnings.append(f"'{ys[0]}' is identical for every row — the chart shows no variation.")

        # 8) A bar with neither a label axis nor a measure (nor the count-fallback) is empty.
        if t == "bar" and x is None and not ys:
            t = "table"

        spec["type"] = t
        spec["x"] = x
        spec["warnings"] = warnings
        spec["critic"] = warnings[-1] if warnings else "Chart passed all sanity checks."
        return spec
    except Exception as exc:  # the critic must never break a query
        spec.setdefault("warnings", [])
        spec["critic"] = f"critic skipped: {exc}"
        return spec


def recommend_chart(question: str, sql: str, operation: str, rows: list[dict]) -> dict:
    """
    Recommend a chart for a query result. Never raises.

    Writes (DML/DDL/...) and empty results return type 'none' so nothing
    misleading is drawn.
    """
    try:
        if (operation or "").upper() != "DQL":
            return _spec("none", reason="non-read operation: no chart")
        if not rows:
            return _spec("none", reason="no rows returned")

        columns = list(rows[0].keys())
        if not columns:
            return _spec("table", reason="result has no columns")

        types = _classify_columns(rows, columns)
        nums = [c for c in columns if types.get(c) == "numeric"]
        times = [c for c in columns if types.get(c) == "temporal"]
        cats = [c for c in columns if types.get(c) == "categorical"]
        # Drop boolean/flag columns from the CHART dimensions (a measure grouped by a
        # true/false flag is the classic useless 2-bar chart). They stay in the table.
        flags = [c for c in cats if _is_flag_col(rows, c)]
        if flags:
            cats = [c for c in cats if c not in flags]
        n_rows = len(rows)

        title = _title_from_question(question)
        options = _options_for(cats, nums, times, n_rows)

        spec = None
        explicit = _detect_explicit(question)
        # Suppress the auto-chart unless the user actually asked for a visual — a named
        # chart type, a generic "chart/graph/plot", or a proportion/breakdown word. A plain
        # lookup ("show me X", "list the payments") returns a clean TABLE instead of an
        # unrequested chart. The `options` are still attached, so the user can open Chart
        # Studio and draw one on demand. (Fork 2: suppress-chart-only, keep row data intact.)
        wants_visual = bool(explicit) or _wants_chart_only(question, explicit) or _wants_proportion(question)
        if not wants_visual:
            t = _spec("table", reason="lookup query — no visualisation requested")
            t["title"] = title
            t["options"] = options
            t["hide_table"] = False
            return t
        if explicit:
            spec = _build_explicit(explicit, cats, times, nums, n_rows)
        if spec is None:
            spec = _build_auto(question, cats, times, nums, n_rows)

        # Chart-critic: audit the proposed spec and repair misleading visuals. This can
        # change spec["type"] (e.g. line→bar), so it must run BEFORE hide_table is decided.
        spec = _critique(spec, question, cats, times, nums, n_rows, rows, types)

        spec["title"] = title
        spec["options"] = options
        # Chart-only: hide the table when a visual was requested AND we produced a real
        # chart (never hide the table when all we can show is a table).
        spec["hide_table"] = (
            _wants_chart_only(question, explicit) and spec["type"] not in ("table", "none")
        )
        return spec
    except Exception as exc:  # absolute last-resort guard: charts must never break a query
        return _spec("table", reason=f"chart inference fallback: {exc}")


def chart_for_results(question: str, sql: str, operation: str,
                      columns: list, rows: list) -> dict:
    """Adapter: the DB agent stores results as `columns` + `rows` (list[list]); the
    recommender expects `list[dict]`. Convert, then recommend. Never raises."""
    try:
        cols = [str(c) for c in (columns or [])]
        dict_rows = [dict(zip(cols, row)) for row in (rows or [])]
        return recommend_chart(question, sql, operation, dict_rows)
    except Exception as exc:
        return _spec("table", reason=f"chart adapter fallback: {exc}")
