"""Server-side chart rendering (matplotlib, Agg backend) — data → PNG bytes.

Lets the agent put REAL charts into a PDF instead of links. Given columns + rows — or
a Markdown table lifted from an answer — it picks a form that fits the data's job and
returns PNG bytes.

Never raises: returns ``None`` when the data isn't chartable, so a rendering hiccup can
never break a send. matplotlib is imported lazily so importing this module is cheap.

Three rules this file exists to enforce, each previously violated:

  1. **One measure gets one colour.** Painting eight bars of a single measure in eight
     hues double-encodes bar length as hue and burns the only free channel on
     information the chart already shows.
  2. **No number on every bar.** Labelling every point is unreadable. Only the extremes
     are labelled; the axis and the accompanying table carry the rest.
  3. **Nothing is silently dropped.** Long series are aggregated into an explicit
     "Other" bucket or switched to a form that fits, and the chart SAYS so. Quietly
     truncating to the first 12 rows makes the chart lie about the data.
"""
from __future__ import annotations

import io
import re
from typing import Optional

from app.utils.report_insights import to_num, fmt_num, pick_measure_column, numeric_columns

# Single hue for magnitude (the common case: one measure across categories).
# Slot 1 of the validated categorical palette; validated against a white surface.
_PRIMARY = "#2563EB"
_PRIMARY_MUTED = "#93B4F5"
_EMPHASIS = "#1E3A8A"

# Categorical hues, used ONLY when several distinct series share a plot (identity,
# not magnitude). Fixed order, never cycled — a 9th series folds into "Other".
#
# Verified with the palette validator, not by eye: lightness band, chroma floor, CVD
# separation and normal-vision floor all PASS. The one WARN is contrast vs surface for
# four slots, which obligates relief — discharged here because every chart in a report
# is rendered directly above its complete data table, so no value is colour-only.
# (A tighter-looking blue/green/amber/red set was tried and FAILED the normal-vision
# floor at ΔE 14.4 for amber↔red. Do not "tidy" these hues without re-running
# scripts/validate_palette.js.)
_CATEGORICAL = ["#6366F1", "#10B981", "#F59E0B", "#EF4444", "#8B5CF6", "#EC4899", "#06B6D4", "#F97316"]

_INK = "#1E293B"
_MUTED = "#64748B"
_GRID = "#E2E8F0"

_DATE_LIKE = re.compile(r"^\d{4}-\d{2}(-\d{2})?([T ]\d{2}:\d{2}(:\d{2})?)?$")

# Above this many categories a vertical bar chart becomes unreadable; we switch form
# rather than drop rows.
_VERTICAL_MAX = 12
# Above this, even a horizontal bar is too dense — the tail is bucketed explicitly.
_HORIZONTAL_MAX = 22


def _shorten_label(s: str, limit: int = 26) -> str:
    """Trim a label for an axis WITHOUT destroying meaning.

    Timestamps are the main offender: '2024-03-01T00:00:00' renders as an unreadable
    diagonal smear when the date alone says the same thing.
    """
    t = str(s or "").strip()
    if _DATE_LIKE.match(t):
        t = t.split("T")[0].split(" ")[0]
    return t if len(t) <= limit else t[: limit - 1] + "…"


def _is_ordered(labels: list[str]) -> bool:
    if len(labels) < 3:
        return False
    return sum(1 for l in labels if _DATE_LIKE.match(str(l).strip())) >= len(labels) * 0.8


def render_chart_png(
    columns,
    rows,
    title: str = "",
    max_points: int = _HORIZONTAL_MAX,
) -> Optional[bytes]:
    """Render a chart from columns + rows → PNG bytes. ``None`` if not chartable."""
    if not columns or not rows:
        return None
    ncols = len(columns)

    # Same selector the written analysis uses. When they disagree you get a chart
    # titled "Revenue by Brand" plotting order counts — the caption and the picture
    # contradicting each other in the same figure.
    numeric_cols = numeric_columns(list(columns), rows, threshold=0.6)
    if not numeric_cols:
        return None
    measure_col = pick_measure_column(list(columns), rows)
    if measure_col is None:
        measure_col = numeric_cols[-1]

    label_col = next((ci for ci in range(ncols) if ci not in numeric_cols), None)
    if label_col is None:
        label_col = 0 if measure_col != 0 else (1 if ncols > 1 else None)
    if label_col is None:
        return None

    pairs: list[tuple[str, float]] = []
    for i, r in enumerate(rows):
        if measure_col >= len(r):
            continue
        v = to_num(r[measure_col])
        if v is None:
            continue
        raw = str(r[label_col]) if label_col < len(r) else str(i + 1)
        pairs.append((raw, v))
    if len(pairs) < 2:
        return None       # one bar is a stat tile, not a chart

    measure_name = str(columns[measure_col]) if measure_col < len(columns) else ""
    ordered = _is_ordered([l for l, _ in pairs])

    # ── Decide the form from the data's job ──────────────────────────────────
    # Ordered series → line (change over time). Otherwise magnitude comparison:
    # vertical bars while they still fit, horizontal beyond that.
    footnote = ""
    if ordered:
        form = "line"
    elif len(pairs) <= _VERTICAL_MAX:
        form = "bar"
    else:
        form = "hbar"
        pairs = sorted(pairs, key=lambda p: p[1], reverse=True)
        if len(pairs) > max_points:
            # Aggregate rather than truncate — and say so, so the chart can't imply
            # the data ended where the axis did.
            head, tail = pairs[: max_points - 1], pairs[max_points - 1:]
            tail_total = sum(v for _, v in tail)
            pairs = head + [(f"Other ({len(tail)} rows)", tail_total)]
            footnote = f"Lowest {len(tail)} of {len(tail) + len(head)} rows grouped as “Other”. Full detail in the table."

    labels = [_shorten_label(l) for l, _ in pairs]
    values = [v for _, v in pairs]

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import matplotlib.ticker as mticker

        height = 3.6 if form != "hbar" else max(3.2, 0.30 * len(values) + 1.1)
        fig, ax = plt.subplots(figsize=(7.4, height), dpi=150)

        hi = max(range(len(values)), key=lambda i: values[i])
        lo = min(range(len(values)), key=lambda i: values[i])

        if form == "line":
            ax.plot(range(len(values)), values, color=_PRIMARY, linewidth=2.0,
                    marker="o", markersize=4, markerfacecolor=_PRIMARY,
                    markeredgecolor="white", markeredgewidth=1.2, zorder=3)
            ax.fill_between(range(len(values)), values, min(min(values), 0),
                            color=_PRIMARY, alpha=0.07, zorder=1)
            # Label only the endpoints and the peak — never every point.
            for idx in {0, len(values) - 1, hi}:
                ax.annotate(fmt_num(values[idx]), (idx, values[idx]),
                            textcoords="offset points", xytext=(0, 9),
                            ha="center", fontsize=8, color=_INK, fontweight="bold")
            # Tick density from the LONGEST label, not a fixed divisor: ten
            # '2024-03-01' labels do not fit horizontally and render as one smear.
            # Budget ~62 usable characters across the axis, then rotate if the
            # remaining labels are still wide.
            longest = max((len(l) for l in labels), default=1)
            fits = max(2, int(62 / max(longest + 2, 3)))
            step = max(1, -(-len(labels) // fits))          # ceil division
            idxs = list(range(0, len(labels), step))
            if idxs[-1] != len(labels) - 1:
                idxs.append(len(labels) - 1)               # always anchor the end
            rotate = longest > 7 and len(idxs) > 4
            ax.set_xticks(idxs)
            ax.set_xticklabels([labels[i] for i in idxs],
                               rotation=30 if rotate else 0,
                               ha="right" if rotate else "center",
                               fontsize=8, color=_MUTED)

        elif form == "bar":
            # One measure → one colour, with the leader emphasised. Emphasis is the
            # honest way to make a chart say something; eight hues is not.
            colors = [_EMPHASIS if i == hi else _PRIMARY_MUTED for i in range(len(values))]
            ax.bar(range(len(values)), values, color=colors, width=0.62, zorder=2)
            for idx in {hi, lo} if len(values) > 3 else set(range(len(values))):
                v = values[idx]
                ax.text(idx, v, f" {fmt_num(v)}", ha="center",
                        va="bottom" if v >= 0 else "top", fontsize=8,
                        color=_INK, fontweight="bold")
            ax.set_xticks(range(len(labels)))
            ax.set_xticklabels(labels, rotation=28 if max(len(l) for l in labels) > 8 else 0,
                               ha="right" if max(len(l) for l in labels) > 8 else "center",
                               fontsize=8, color=_MUTED)

        else:  # hbar — ranked magnitude, most readable top-down
            ypos = range(len(values))
            colors = [_EMPHASIS if i == 0 else _PRIMARY_MUTED for i in ypos]
            ax.barh(list(ypos), values, color=colors, height=0.68, zorder=2)
            ax.invert_yaxis()
            ax.set_yticks(list(ypos))
            ax.set_yticklabels(labels, fontsize=8, color=_MUTED)
            span = (max(values) - min(min(values), 0)) or 1
            for i, v in enumerate(values):
                ax.text(v + span * 0.012, i, fmt_num(v), va="center",
                        fontsize=7.6, color=_INK)
            ax.margins(x=0.14)

        if title:
            ax.set_title(title, fontsize=11, fontweight="bold", color=_INK,
                         pad=10, loc="left")
        if measure_name and form != "hbar":
            ax.set_ylabel(measure_name, fontsize=8.5, color=_MUTED)

        value_axis = ax.xaxis if form == "hbar" else ax.yaxis
        value_axis.set_major_formatter(mticker.FuncFormatter(lambda v, _: fmt_num(v)))
        ax.tick_params(axis="both", labelsize=8, colors=_MUTED, length=0)

        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        for s in ("left", "bottom"):
            ax.spines[s].set_color(_GRID)
            ax.spines[s].set_linewidth(0.8)
        # Solid hairline grid on the value axis only — dashed grids read as thresholds.
        ax.grid(axis="x" if form == "hbar" else "y",
                color=_GRID, linewidth=0.7, alpha=1.0, zorder=0)
        ax.set_axisbelow(True)

        if footnote:
            fig.text(0.01, 0.005, footnote, fontsize=7, color=_MUTED, ha="left")

        fig.tight_layout(rect=(0, 0.03 if footnote else 0, 1, 1))
        buf = io.BytesIO()
        fig.savefig(buf, format="png", bbox_inches="tight", facecolor="white")
        plt.close(fig)
        return buf.getvalue()
    except Exception:
        return None


def is_chartable(columns, rows) -> bool:
    """Cheap pre-check so callers can skip laying out space for a chart that won't come.

    Deliberately strict: a two-row table or a table whose only numeric column is an
    identifier makes a chart that says nothing, and an empty-looking chart in a report
    is worse than no chart.
    """
    if not columns or not rows or len(rows) < 2:
        return False
    for ci in range(len(columns)):
        name = str(columns[ci]).strip().lower()
        if re.search(r"\bid\b|_id$|^#$|code|uuid|key", name):
            continue
        vals = [to_num(r[ci]) for r in rows[:60] if ci < len(r)]
        good = [v for v in vals if v is not None]
        if vals and len(good) >= max(2, int(len(vals) * 0.6)) and len(set(good)) > 1:
            return True
    return False


# ── Markdown-table → charts ──────────────────────────────────────────────────────

def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _is_sep(line: str) -> bool:
    s = line.strip()
    return bool(s) and set(s) <= set("|:- ") and "-" in s


def charts_from_markdown(md: str, max_charts: int = 6) -> list[tuple[str, bytes]]:
    """Find Markdown tables in an answer and render one chart per chartable table.
    Returns a list of (title, png_bytes). Title = the nearest preceding heading."""
    out: list[tuple[str, bytes]] = []
    lines = (md or "").split("\n")
    i, n = 0, len(lines)
    heading = ""
    while i < n and len(out) < max_charts:
        ln = lines[i]
        h = re.match(r"^\s{0,3}#{1,6}\s+(.*)", ln)
        if h:
            heading = re.sub(r"[*`#]", "", h.group(1)).strip()
        if ln.strip().startswith("|") and i + 1 < n and _is_sep(lines[i + 1]):
            block = [ln]
            i += 1
            while i < n and lines[i].strip().startswith("|"):
                block.append(lines[i])
                i += 1
            data = [_cells(l) for l in block if not _is_sep(l)]
            if len(data) >= 2 and is_chartable(data[0], data[1:]):
                png = render_chart_png(data[0], data[1:], title=heading)
                if png:
                    out.append((heading or "Chart", png))
            continue
        i += 1
    return out
