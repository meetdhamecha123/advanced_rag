"""
charts.py
=========
Dynamic chart recommendation for NL2SQL query results.

The engine returns `rows` (list[dict]) + the SQL + the operation class. This module
inspects the *shape* of that result (column count, per-column type, row count) and the
user's question, then returns a small JSON "chart spec" describing how the frontend
should visualise it.

Design contract — this function MUST NEVER raise:
  * Every branch is wrapped; any unexpected input degrades to a {"type": "table"} spec.
  * The spec contains only column NAMES and light metadata, never the data values, so the
    payload stays tiny and the frontend renders straight from the rows it already has.

Spec schema (all keys always present):
  {
    "type":   "bar"|"line"|"area"|"pie"|"doughnut"|"scatter"|"bubble"|
              "histogram"|"kpi"|"heatmap"|"funnel"|
              "scatter3d"|"surface3d"|"bar3d"|"table"|"none",
    "x":      <column name or None>,        # category / time / first numeric (scatter)
    "y":      [<numeric column>, ...],       # one or more measures
    "z":      <numeric column or None>,      # 3rd axis for 3D scatter
    "series": <categorical column or None>,  # grouping (grouped bar / heatmap / 3D surface)
    "size":   <numeric column or None>,      # bubble radius
    "title":  <str>,
    "reason": <str>,                         # why this chart was chosen (for tooltips/debug)
    "options": [<type>, ...],                # alternative chart types the UI may offer
  }

2D charts render with Chart.js; "scatter3d"/"surface3d" render with Plotly; the ECharts-GL
family ("bar3d", "scattergl", "polarbar3d", "map3d", "graphgl", "globe", "bar3d_globe",
"lines3d", "flowgl") renders with Apache ECharts + ECharts-GL. GL geo/vector types use the
extra spec keys lat/lon/lat2/lon2/u/v and are only proposed when matching columns exist.

"none" means "do not draw a chart" (e.g. a write operation, or no rows).
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

# How many rows we sample for type inference (full result is still charted client-side).
_SAMPLE = 200
# Small-category threshold below which a pie/doughnut reads better than a bar.
_PIE_MAX_SLICES = 8

_ALL_TYPES = [
    "bar", "line", "area", "pie", "doughnut", "scatter", "bubble",
    "histogram", "kpi", "heatmap", "funnel",
    # 3D (Plotly / ECharts-GL)
    "scatter3d", "surface3d", "bar3d",
    # ECharts-GL family
    "scattergl", "polarbar3d", "map3d", "graphgl", "globe", "bar3d_globe", "lines3d", "flowgl",
    "table",
]

# Question keywords -> explicit chart type. Order matters (first hit wins); more specific
# multi-word phrases are checked before short ambiguous tokens. 3D phrases are checked
# before their 2D namesakes (e.g. "3d scatter" before "scatter").
_EXPLICIT_KEYWORDS: list[tuple[tuple[str, ...], str]] = [
    (("doughnut", "donut"), "doughnut"),
    (("pie chart", "pie",), "pie"),
    # --- ECharts-GL geo / network (most specific phrases first) ---
    (("flight lines", "flight line", "flight path", "flight map", "great circle",
      "route map", "routes map", "3d lines", "gl lines"), "lines3d"),
    (("flow field", "flowgl", "flow gl", "vector field", "flow map"), "flowgl"),
    (("bar on globe", "bars on globe", "globe bar", "bar globe", "3d bar on globe",
      "3d bars on globe"), "bar3d_globe"),
    (("globe", "3d earth", "3d globe", "world globe", "earth map"), "globe"),
    (("3d map", "map3d", "geo map", "geographic map", "choropleth", "region map",
      "country map", "map of"), "map3d"),
    (("network graph", "graph network", "node graph", "relationship graph", "gl graph",
      "3d graph", "force graph"), "graphgl"),
    (("scatter gl", "scattergl", "gl scatter", "dense scatter", "point cloud", "webgl scatter"), "scattergl"),
    (("3d polar", "polar bar", "3d polar bar", "polar3d"), "polarbar3d"),
    # --- existing 3D (Plotly / ECharts-GL bar) ---
    (("3d bar", "bar 3d", "3d column", "column 3d", "3-d bar"), "bar3d"),
    (("3d scatter", "scatter 3d", "3-d scatter", "3d plot", "three dimensional", "three-dimensional"), "scatter3d"),
    (("3d surface", "surface plot", "surface chart", "surface"), "surface3d"),
    (("3d",), "scatter3d"),
    (("histogram", "distribution"), "histogram"),
    (("scatter", "correlation", "relationship"), "scatter"),
    (("bubble",), "bubble"),
    (("heatmap", "heat map"), "heatmap"),
    (("funnel", "conversion"), "funnel"),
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
    """Numeric columns that are really identifiers shouldn't be charted as measures."""
    n = (name or "").strip().lower()
    return n == "id" or n.endswith("_id") or n.endswith(" id") or n.endswith("id_")


def _classify_columns(rows: list[dict], columns: list[str]) -> dict[str, str]:
    """Map each column to 'numeric' | 'temporal' | 'categorical' | 'empty'."""
    types: dict[str, str] = {}
    sample = rows[:_SAMPLE]
    for col in columns:
        vals = [r.get(col) for r in sample if r.get(col) is not None]
        if not vals:
            types[col] = "empty"
        elif all(_is_number(v) for v in vals):
            # Demote identifier-like numeric columns to categorical labels.
            types[col] = "categorical" if _looks_like_id(col) else "numeric"
        elif all(_is_temporal(v) for v in vals):
            types[col] = "temporal"
        else:
            types[col] = "categorical"
    return types


# --------------------------------------------------------------------------- geo / graph roles
_REGION_NAMES = ("country", "region", "state", "province", "nation", "territory")
_SOURCE_NAMES = ("source", "src", "from", "from_id", "parent", "caller")
_TARGET_NAMES = ("target", "dst", "dest", "to", "to_id", "child", "callee")


def _is_lat(n: str) -> bool:
    return n in ("lat", "latitude") or "latitude" in n or n.endswith("_lat")


def _is_lon(n: str) -> bool:
    return n in ("lon", "lng", "long", "longitude") or "longitude" in n or n.endswith("_lon") or n.endswith("_lng")


def _geo_roles(columns: list[str]) -> dict:
    """Detect geographic / graph columns by name so GL charts only fire when usable."""
    low = {c: (c or "").strip().lower() for c in columns}
    lats = [c for c in columns if _is_lat(low[c])]
    lons = [c for c in columns if _is_lon(low[c])]
    regions = [c for c in columns
               if low[c] in _REGION_NAMES or any(k in low[c] for k in ("country", "region", "province"))]
    sources = [c for c in columns if low[c] in _SOURCE_NAMES]
    targets = [c for c in columns if low[c] in _TARGET_NAMES]
    return {
        "lat": lats[0] if lats else None,
        "lon": lons[0] if lons else None,
        "lat2": lats[1] if len(lats) > 1 else None,
        "lon2": lons[1] if len(lons) > 1 else None,
        "region": regions[0] if regions else None,
        "source": sources[0] if sources else None,
        "target": targets[0] if targets else None,
    }


# --------------------------------------------------------------------------- spec builder
def _spec(
    type_: str,
    *,
    x: Optional[str] = None,
    y: Optional[list[str]] = None,
    z: Optional[str] = None,
    series: Optional[str] = None,
    size: Optional[str] = None,
    lat: Optional[str] = None,
    lon: Optional[str] = None,
    lat2: Optional[str] = None,
    lon2: Optional[str] = None,
    u: Optional[str] = None,
    v: Optional[str] = None,
    title: str = "",
    reason: str = "",
    options: Optional[list[str]] = None,
    hide_table: bool = False,
) -> dict:
    return {
        "type": type_,
        "x": x,
        "y": list(y or []),
        "z": z,
        "series": series,
        "size": size,
        # geo / vector roles for ECharts-GL types (map / globe / flight-lines / flow)
        "lat": lat,
        "lon": lon,
        "lat2": lat2,
        "lon2": lon2,
        "u": u,
        "v": v,
        "title": title,
        "reason": reason,
        "options": options or [],
        # When True the UI shows ONLY the chart (no SQL / data table) — set when the
        # user explicitly asked for a chart/graph and a real visual could be produced.
        "hide_table": hide_table,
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


def _options_for(cats, nums, times, n_rows, geo) -> list[str]:
    """Alternative chart types the UI may offer as toggle buttons for this result."""
    opts: list[str] = []
    if (cats or times) and nums:
        opts += ["bar", "line"]
    if cats and len(nums) >= 1 and n_rows <= 50:
        opts.append("pie")
    if len(nums) >= 2:
        opts.append("scatter")
    if len(nums) >= 3:
        opts.append("scatter3d")          # Plotly 3D scatter (3+ measures)
    if len(cats) >= 2 and len(nums) >= 1:
        opts.append("surface3d")          # Plotly 3D surface (grid: two categories + measure)
    if len(cats) >= 1 and len(nums) >= 1:
        opts.append("bar3d")              # ECharts-GL 3D bars (category[+category] + measure)
    # --- ECharts-GL family (only when the data shape supports them) ---
    if len(nums) >= 2:
        opts.append("scattergl")          # large-scale GL scatter
    if (cats or times) and len(nums) >= 1:
        opts.append("polarbar3d")         # polar bar
    if geo.get("region") and len(nums) >= 1:
        opts.append("map3d")              # 3D choropleth map
    if len(cats) >= 2:
        opts.append("graphgl")            # GL relationship graph
    if geo.get("lat") and geo.get("lon"):
        opts.append("globe")              # 3D globe (points)
        if len(nums) >= 1:
            opts.append("bar3d_globe")    # 3D bars on globe
    if geo.get("lat2") and geo.get("lon2"):
        opts.append("lines3d")            # flight lines on globe
    if len(nums) >= 4:
        opts.append("flowgl")             # GL flow field (x,y,u,v)
    if len(nums) >= 1:
        opts.append("histogram")
    opts.append("table")
    # de-dupe, preserve order
    seen, out = set(), []
    for o in opts:
        if o not in seen:
            seen.add(o)
            out.append(o)
    return out


def _build_explicit(kind, cats, times, nums, n_rows, geo) -> Optional[dict]:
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
    if kind == "bubble":
        if len(nums) >= 3:
            return _spec("bubble", x=nums[0], y=[nums[1]], size=nums[2], reason="requested")
        if len(nums) >= 2:
            return _spec("scatter", x=nums[0], y=[nums[1]], reason="bubble needs 3 measures; using scatter")
        return None
    if kind == "histogram":
        if nums:
            return _spec("histogram", x=nums[0], y=[nums[0]], reason="requested")
        return None
    if kind == "scatter3d":
        if len(nums) >= 3:
            return _spec("scatter3d", x=nums[0], y=[nums[1]], z=nums[2], reason="requested 3D scatter")
        if len(nums) >= 2:
            return _spec("scatter", x=nums[0], y=[nums[1]],
                         reason="3D needs 3 measures; using 2D scatter")
        return None
    if kind == "surface3d":
        if len(cats) >= 2 and nums:
            return _spec("surface3d", x=cats[0], series=cats[1], y=[nums[0]],
                         reason="requested 3D surface")
        if len(nums) >= 3:
            return _spec("scatter3d", x=nums[0], y=[nums[1]], z=nums[2],
                         reason="surface needs a grid; using 3D scatter")
        return None
    if kind == "bar3d":
        if len(cats) >= 2 and nums:
            return _spec("bar3d", x=cats[0], series=cats[1], y=[nums[0]],
                         reason="requested 3D bar (grid)")
        if len(cats) >= 1 and nums:
            return _spec("bar3d", x=cats[0], y=[nums[0]], reason="requested 3D bar")
        if times and nums:
            return _spec("bar3d", x=times[0], y=[nums[0]], reason="requested 3D bar")
        return None
    # ---------------------------------------------------------------- ECharts-GL family
    if kind == "scattergl":
        if len(nums) >= 2:
            return _spec("scattergl", x=nums[0], y=[nums[1]], reason="requested GL scatter")
        return None
    if kind == "polarbar3d":
        axis = cat or tim
        if axis and nums:
            return _spec("polarbar3d", x=axis, y=[nums[0]], reason="requested polar bar")
        return None
    if kind == "map3d":
        if geo.get("region") and nums:
            return _spec("map3d", x=geo["region"], y=[nums[0]], reason="requested 3D map")
        return None
    if kind == "graphgl":
        src = geo.get("source") or (cats[0] if len(cats) >= 1 else None)
        tgt = geo.get("target") or (cats[1] if len(cats) >= 2 else None)
        if src and tgt:
            return _spec("graphgl", x=src, series=tgt,
                         size=(nums[0] if nums else None), reason="requested GL graph")
        return None
    # Lat/lon are numeric but are NOT measures — exclude them from the value pool.
    _geo_cols = {geo.get(k) for k in ("lat", "lon", "lat2", "lon2")} - {None}
    measures = [n for n in nums if n not in _geo_cols]

    if kind == "globe":
        if geo.get("lat") and geo.get("lon"):
            return _spec("globe", lat=geo["lat"], lon=geo["lon"],
                         size=(measures[0] if measures else None), reason="requested globe")
        return None
    if kind == "bar3d_globe":
        if geo.get("lat") and geo.get("lon") and measures:
            return _spec("bar3d_globe", lat=geo["lat"], lon=geo["lon"], y=[measures[0]],
                         reason="requested 3D bars on globe")
        if geo.get("lat") and geo.get("lon"):
            return _spec("globe", lat=geo["lat"], lon=geo["lon"],
                         reason="no measure; showing globe points")
        return None
    if kind == "lines3d":
        if geo.get("lat") and geo.get("lon") and geo.get("lat2") and geo.get("lon2"):
            return _spec("lines3d", lat=geo["lat"], lon=geo["lon"],
                         lat2=geo["lat2"], lon2=geo["lon2"],
                         size=(measures[0] if measures else None), reason="requested flight lines")
        return None
    if kind == "flowgl":
        if len(nums) >= 4:
            return _spec("flowgl", x=nums[0], y=[nums[1]], u=nums[2], v=nums[3],
                         reason="requested flow field")
        return None
    if kind == "kpi":
        if nums:
            return _spec("kpi", y=nums, reason="requested")
        return None
    if kind == "heatmap":
        if len(cats) >= 2 and nums:
            return _spec("heatmap", x=cats[0], series=cats[1], y=[nums[0]], reason="requested")
        return None
    if kind == "funnel":
        if label_axis and nums:
            return _spec("funnel", x=label_axis, y=[nums[0]], reason="requested")
        return None
    if kind == "table":
        return _spec("table", reason="requested")
    return None


def _build_auto(cats, times, nums, n_rows) -> dict:
    """Heuristic data-shape -> chart selection (the core dynamic logic)."""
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
        if len(nums) == 1 and 1 < n_rows <= _PIE_MAX_SLICES:
            return _spec("pie", x=cat, y=[nums[0]], reason="few categories, part-to-whole")
        return _spec("bar", x=cat, y=nums, reason="categorical comparison")

    # Two categories + a measure -> grouped bar / heatmap.
    if len(cats) >= 2 and nums:
        return _spec("bar", x=cats[0], series=cats[1], y=[nums[0]],
                     reason="two categories grouped by a measure")

    # Two or more pure numerics -> scatter / bubble.
    if len(nums) >= 3 and not cats and not times:
        return _spec("bubble", x=nums[0], y=[nums[1]], size=nums[2], reason="three numeric measures")
    if len(nums) >= 2 and not cats and not times:
        return _spec("scatter", x=nums[0], y=[nums[1]], reason="two numeric measures")

    # One numeric column over many rows -> distribution.
    if len(nums) == 1 and not cats and not times and n_rows > 1:
        return _spec("histogram", x=nums[0], y=[nums[0]], reason="numeric distribution")

    # Anything else -> table is always safe.
    return _spec("table", reason="no better visual fit")


def recommend_chart(question: str, sql: str, operation: str, rows: list[dict]) -> dict:
    """
    Recommend a chart for a query result. Never raises.

    Writes (DML/DDL/...) and empty results return type 'none'/'table' so nothing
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
        geo = _geo_roles(columns)
        n_rows = len(rows)

        title = _title_from_question(question)
        options = _options_for(cats, nums, times, n_rows, geo)

        spec = None
        explicit = _detect_explicit(question)
        if explicit:
            spec = _build_explicit(explicit, cats, times, nums, n_rows, geo)
        if spec is None:
            spec = _build_auto(cats, times, nums, n_rows)

        spec["title"] = title
        spec["options"] = options
        # Chart-only: hide SQL + table when a visual was requested AND we produced a real
        # chart (never hide the table when all we can show is a table).
        spec["hide_table"] = (
            _wants_chart_only(question, explicit) and spec["type"] not in ("table", "none")
        )
        return spec
    except Exception as exc:  # absolute last-resort guard: charts must never break a query
        return _spec("table", reason=f"chart inference fallback: {exc}")
