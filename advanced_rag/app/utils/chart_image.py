"""Server-side chart rendering (matplotlib, Agg backend) — data → PNG bytes.

Lets the agent put REAL charts into a PDF (and, later, Slack) instead of links. Given
columns + rows — or a Markdown table lifted from an answer — it picks a sensible chart
(bar for a category × number, line for many ordered points) and returns PNG bytes.

Never raises: returns ``None`` when the data isn't chartable, so a rendering hiccup can
never break a send. matplotlib is imported lazily so importing this module is cheap and
safe even if matplotlib is absent.
"""
from __future__ import annotations

import io
import re
from typing import Optional

# CVD-validated categorical palette (matches the app's dashboard palette).
_PALETTE = ["#6366F1", "#10B981", "#F59E0B", "#EF4444", "#8B5CF6", "#EC4899", "#06B6D4", "#F97316"]


def _to_num(v) -> Optional[float]:
    if v is None:
        return None
    s = str(v).strip().replace(",", "").replace("$", "").replace("%", "").replace("₹", "")
    if s in ("", "-", "—", "null", "None", "NULL"):
        return None
    m = re.search(r"-?\d+(\.\d+)?", s)
    try:
        return float(m.group(0)) if m else None
    except Exception:
        return None


def _fmt(v: float) -> str:
    a = abs(v)
    if a >= 1e9:
        return f"{v / 1e9:.1f}B"
    if a >= 1e6:
        return f"{v / 1e6:.1f}M"
    if a >= 1e3:
        return f"{v / 1e3:.1f}k"
    return f"{v:,.0f}" if a >= 1 else f"{v:.2f}"


def render_chart_png(columns, rows, title: str = "", max_points: int = 12) -> Optional[bytes]:
    """Render a bar/line chart from columns + rows → PNG bytes. None if not chartable."""
    if not columns or not rows:
        return None
    ncols = len(columns)
    sample = rows[:60]

    # Which columns are numeric (>= 60% parseable in the sample)?
    numeric_cols: list[int] = []
    for ci in range(ncols):
        vals = [_to_num(r[ci]) for r in sample if ci < len(r)]
        good = [v for v in vals if v is not None]
        if vals and len(good) >= max(1, int(len(vals) * 0.6)):
            numeric_cols.append(ci)
    if not numeric_cols:
        return None
    measure_col = numeric_cols[0]
    label_col = next((ci for ci in range(ncols) if ci not in numeric_cols), None)
    if label_col is None:
        label_col = 1 if (measure_col == 0 and ncols > 1) else None

    labels = [
        (str(r[label_col]) if (label_col is not None and label_col < len(r)) else str(i + 1))
        for i, r in enumerate(rows)
    ]
    values = [(_to_num(r[measure_col]) if measure_col < len(r) else None) or 0.0 for r in rows]
    pairs = list(zip(labels, values))[:max_points]
    if not pairs:
        return None
    labels = [p[0][:20] for p in pairs]
    values = [p[1] for p in pairs]

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots(figsize=(7.4, 3.7), dpi=130)
        measure_name = str(columns[measure_col]) if measure_col < len(columns) else ""
        is_line = len(pairs) > 8
        if is_line:
            ax.plot(range(len(values)), values, marker="o", markersize=4,
                    color=_PALETTE[0], linewidth=2.2)
            ax.fill_between(range(len(values)), values, color=_PALETTE[0], alpha=0.08)
        else:
            colors = _PALETTE[: len(values)] if len(values) <= len(_PALETTE) else [_PALETTE[0]] * len(values)
            ax.bar(range(len(values)), values, color=colors, width=0.68)
            for i, v in enumerate(values):
                ax.text(i, v, _fmt(v), ha="center",
                        va="bottom" if v >= 0 else "top", fontsize=7.5, color="#334155")

        ax.set_xticks(range(len(labels)))
        ax.set_xticklabels(labels, rotation=30, ha="right", fontsize=8, color="#334155")
        ax.tick_params(axis="y", labelsize=8, colors="#334155")
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: _fmt(v)))
        if title:
            ax.set_title(title[:70], fontsize=11.5, fontweight="bold", color="#0f172a", pad=8)
        if measure_name:
            ax.set_ylabel(measure_name[:28], fontsize=8.5, color="#475569")
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        for s in ("left", "bottom"):
            ax.spines[s].set_color("#cbd5e1")
        ax.grid(axis="y", alpha=0.18, linewidth=0.6)
        fig.tight_layout()

        buf = io.BytesIO()
        fig.savefig(buf, format="png", bbox_inches="tight", facecolor="white")
        plt.close(fig)
        return buf.getvalue()
    except Exception:
        return None


# ── Markdown-table → charts ──────────────────────────────────────────────────────

def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _is_sep(line: str) -> bool:
    s = line.strip()
    return bool(s) and set(s) <= set("|:- ") and "-" in s


def charts_from_markdown(md: str, max_charts: int = 4) -> list[tuple[str, bytes]]:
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
            if len(data) >= 2:
                png = render_chart_png(data[0], data[1:], title=heading)
                if png:
                    out.append((heading or "Chart", png))
            continue
        i += 1
    return out
