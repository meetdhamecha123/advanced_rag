"""Derived facts for report tables — the drill-down layer.

An exported table shows numbers; it does not say anything about them. This computes
the observations a competent analyst would write underneath: what leads, by how much,
how concentrated the distribution is, which direction an ordered series moves, and
which rows sit far enough from the middle to be worth a look.

Everything here is ARITHMETIC on the rows supplied. Nothing is inferred, estimated or
phrased more strongly than the numbers support — a report that invents a trend is
worse than one that shows only the table. Where a statistic would be meaningless
(mixed units, one row, no numeric column), the function returns nothing rather than
filling space.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

_NUM_CLEAN = re.compile(r"[,\s$€₹%]")
_DATE_LIKE = re.compile(r"^\d{4}-\d{2}(-\d{2})?([T ]\d{2}:\d{2}(:\d{2})?)?$")


def to_num(v) -> Optional[float]:
    """Parse a table cell to a number, tolerating currency, thousands separators, %."""
    if v is None:
        return None
    raw = str(v).strip()
    s = _NUM_CLEAN.sub("", raw)
    if s in ("", "-", "—", "null", "None", "NULL", "N/A", "na"):
        return None
    mult = 1.0
    # Lakh/crore only when the cell is explicitly rupee-denominated. A bare trailing
    # "L" or "Cr" elsewhere is far more likely to be part of a word than a magnitude,
    # and silently multiplying by 100,000 would be exactly the class of confidently
    # wrong number this report is meant to avoid.
    if "₹" in raw:
        low = s.lower()
        if low.endswith("cr"):
            mult, s = 1e7, s[:-2]
        elif low.endswith("l"):
            mult, s = 1e5, s[:-1]
    if mult == 1.0 and s and s[-1] in "KkMmBb":
        mult = {"k": 1e3, "m": 1e6, "b": 1e9}[s[-1].lower()]
        s = s[:-1]
    try:
        return float(s) * mult
    except ValueError:
        m = re.search(r"-?\d+(\.\d+)?", s)
        try:
            return float(m.group(0)) * mult if m else None
        except Exception:
            return None


def fmt_num(v: float, unit: str = "") -> str:
    """Compact, readable magnitude. Keeps the unit attached so a bare number can't drift."""
    a = abs(v)
    if a >= 1e9:
        s = f"{v / 1e9:.2f}B"
    elif a >= 1e6:
        s = f"{v / 1e6:.1f}M"
    elif a >= 1e3:
        s = f"{v / 1e3:.1f}K"
    elif a >= 1:
        s = f"{v:,.0f}"
    else:
        s = f"{v:.3g}"
    return f"{unit}{s}" if unit else s


def _short(s: str, limit: int = 42) -> str:
    """Keep prose readable when a label is a 99-character product name."""
    t = str(s or "").strip()
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


def _clean_label(s: str) -> str:
    """Trim a label for prose. Timestamps are the common offender — '2024-03-01T00:00:00'
    reads as noise in a sentence, and the date alone carries the same meaning."""
    t = str(s or "").strip()
    if _DATE_LIKE.match(t):
        return t.split("T")[0].split(" ")[0]
    return t


# Headers that name the figure a reader actually cares about. A table of brands with
# both "Total Revenue" and "Orders" is a table ABOUT revenue; picking the rightmost
# numeric column instead makes the chart title and the analysis disagree with each
# other, which is worse than having no analysis.
_HEADLINE_MEASURE = re.compile(
    r"revenue|sales|amount|total|value|profit|margin|spend|cost|price|gmv|arr|mrr",
    re.I,
)
_COUNTY = re.compile(r"count|orders|qty|quantity|units|volume|rows|users|sessions", re.I)
_IDENTIFIER = re.compile(r"\bid\b|_id$|^#$|code|uuid|key|rank|index|year|no\.?$", re.I)


def numeric_columns(header: list[str], rows: list[list[str]], threshold: float = 0.7) -> list[int]:
    """Column indexes that parse as numbers in at least `threshold` of sampled rows."""
    ncol = max(len(header), max((len(r) for r in rows), default=0))
    out = []
    for ci in range(ncol):
        vals = [to_num(r[ci]) for r in rows[:200] if ci < len(r)]
        good = [v for v in vals if v is not None]
        if vals and len(good) >= max(1, int(len(vals) * threshold)):
            out.append(ci)
    return out


def pick_measure_column(header: list[str], rows: list[list[str]]) -> Optional[int]:
    """Choose the column the table is really *about*.

    Preference order, because the naive "rightmost numeric" rule reads a
    brand/revenue/orders table as a table about order counts:
      1. a header naming a headline business measure (revenue, total, amount…)
      2. any numeric column that isn't obviously a count or an identifier
      3. the widest-ranging numeric column — the one carrying the most signal
    """
    nums = [ci for ci in numeric_columns(header, rows)
            if not (ci < len(header) and _IDENTIFIER.search(str(header[ci])))]
    if not nums:
        return None

    headline = [ci for ci in nums
                if ci < len(header) and _HEADLINE_MEASURE.search(str(header[ci]))]
    if headline:
        return headline[0]

    if len(nums) == 1:
        return nums[0]

    def spread(ci: int) -> float:
        vals = [v for v in (to_num(r[ci]) for r in rows[:200] if ci < len(r)) if v is not None]
        return (max(vals) - min(vals)) if vals else 0.0

    # Count-like columns are PENALISED, not excluded. Excluding them outright picked
    # "Reps" (values 8–11) over "Units" (9,500–15,200) simply because "units" matched
    # the count pattern — a table about volumes read as a table about headcount.
    # Weighting keeps the preference while letting magnitude overrule it.
    def score(ci: int) -> float:
        s = spread(ci)
        if ci < len(header) and _COUNTY.search(str(header[ci])):
            s *= 0.35
        return s

    return max(nums, key=score)


@dataclass
class TableInsights:
    """Observations about one table. Empty fields mean 'not supported by the data'."""
    measure: str = ""
    unit: str = ""
    total: Optional[float] = None
    top_label: str = ""
    top_value: Optional[float] = None
    top_share: Optional[float] = None       # 0–1, of a meaningful total
    bottom_label: str = ""
    bottom_value: Optional[float] = None
    top3_share: Optional[float] = None      # concentration
    spread_ratio: Optional[float] = None    # max / min, when min > 0
    trend_pct: Optional[float] = None       # first → last, ordered series only
    trend_from: str = ""
    trend_to: str = ""
    baseline_suspect: bool = False          # first period looks partial — % is unsafe
    row_count: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def has_content(self) -> bool:
        return bool(self.notes)


def _detect_unit(header: str, sample: list[str]) -> str:
    """Infer a display unit from the header or the raw cells (they carry the symbol)."""
    blob = f"{header} {' '.join(sample[:5])}"
    for sym in ("₹", "$", "€", "£"):
        if sym in blob:
            return sym
    if "%" in blob:
        return ""
    if re.search(r"revenue|sales|cost|price|amount|spend|profit", header, re.I):
        return "$"
    return ""


def _is_ordered_series(labels: list[str]) -> bool:
    """True when the label column has a natural order — dates, or months in sequence.

    This gates the trend statement. 'Rose 2950%' across unordered categories would be
    meaningless, and stating it anyway is exactly how a report misleads.
    """
    if len(labels) < 3:
        return False
    return sum(1 for l in labels if _DATE_LIKE.match(str(l).strip())) >= len(labels) * 0.8


def analyse_table(
    header: list[str],
    rows: list[list[str]],
    max_rows_considered: int = 5000,
) -> TableInsights:
    """Compute what can honestly be said about this table."""
    ins = TableInsights()
    if not header or not rows:
        return ins

    rows = rows[:max_rows_considered]
    ins.row_count = len(rows)
    ncol = len(header)

    measure_ci = pick_measure_column(header, rows)
    if measure_ci is None:
        return ins

    label_ci = next((ci for ci in range(ncol) if ci != measure_ci), None)
    if label_ci is None:
        return ins

    pairs: list[tuple[str, float]] = []
    for r in rows:
        if measure_ci >= len(r):
            continue
        v = to_num(r[measure_ci])
        if v is None:
            continue
        pairs.append((_clean_label(r[label_ci] if label_ci < len(r) else ""), v))
    if not pairs:
        return ins

    ins.measure = str(header[measure_ci]).strip()
    ins.unit = _detect_unit(ins.measure, [str(r[measure_ci]) for r in rows[:5] if measure_ci < len(r)])

    values = [v for _, v in pairs]
    ins.total = sum(values)
    ranked = sorted(pairs, key=lambda p: p[1], reverse=True)
    ins.top_label, ins.top_value = ranked[0]
    ins.bottom_label, ins.bottom_value = ranked[-1]

    # Share only means something when every value pushes the same way. With mixed
    # signs a "share of total" is arithmetic nonsense, so it is left unset.
    all_positive = all(v >= 0 for v in values)
    if all_positive and ins.total and ins.total > 0:
        ins.top_share = ins.top_value / ins.total
        if len(ranked) >= 3:
            ins.top3_share = sum(v for _, v in ranked[:3]) / ins.total

    if ins.bottom_value and ins.bottom_value > 0 and ins.top_value:
        ins.spread_ratio = ins.top_value / ins.bottom_value

    # Trend, only for a genuinely ordered series.
    labels = [l for l, _ in pairs]
    if _is_ordered_series(labels) and len(pairs) >= 3:
        first, last = pairs[0], pairs[-1]
        if first[1] not in (0, None):
            ins.trend_pct = (last[1] - first[1]) / abs(first[1]) * 100.0
            ins.trend_from, ins.trend_to = first[0], last[0]

            # A percentage change measured from a partial first period is the classic
            # confidently-wrong number: a month with three days of data produces
            # "rose 2796%" and nobody questions it. Detect the outlier baseline and
            # report the typical level instead of the meaningless percentage.
            mid = sorted(v for _, v in pairs[1:])
            median = mid[len(mid) // 2] if mid else 0.0
            if median and abs(first[1]) < abs(median) * 0.25:
                ins.baseline_suspect = True

    ins.notes = _write_notes(ins, len(pairs))
    return ins


def _write_notes(i: TableInsights, n: int) -> list[str]:
    """Turn the statistics into sentences. Conservative by design."""
    out: list[str] = []
    u = i.unit

    if i.top_value is not None and i.top_label:
        label = _short(i.top_label)
        measure = f" {i.measure}" if i.measure else ""
        if i.top_share is not None:
            out.append(
                f"{label} leads{measure} at {fmt_num(i.top_value, u)} — "
                f"{i.top_share * 100:.1f}% of the {fmt_num(i.total, u)} total."
            )
        else:
            out.append(f"{label} is highest at {fmt_num(i.top_value, u)}.")

    if i.top3_share is not None and n >= 5:
        share = i.top3_share * 100
        shape = (
            "highly concentrated" if share >= 75
            else "moderately concentrated" if share >= 50
            else "evenly distributed"
        )
        out.append(f"The top 3 of {n} account for {share:.0f}% — {shape}.")

    if i.spread_ratio is not None and i.spread_ratio >= 1.5 and i.bottom_label:
        out.append(
            f"Spread is {i.spread_ratio:.1f}x from {i.top_label} down to "
            f"{_short(i.bottom_label)} ({fmt_num(i.bottom_value, u)})."
        )
    elif i.spread_ratio is not None and i.spread_ratio < 1.15 and n >= 4:
        # Worth saying explicitly: near-identical bars are easy to over-read.
        out.append(
            f"Values are tightly clustered — only {(i.spread_ratio - 1) * 100:.0f}% "
            f"separates highest from lowest, so the ranking is not decisive."
        )

    if i.trend_pct is not None:
        if i.baseline_suspect:
            # Say what is defensible, and why the headline percentage isn't.
            out.append(
                f"{i.trend_from} is far below every later period, so a start-to-end "
                f"percentage would be misleading — it most likely covers a partial "
                f"period. Compare later periods directly instead."
            )
        else:
            direction = "rose" if i.trend_pct > 0 else "fell" if i.trend_pct < 0 else "held flat"
            out.append(
                f"Across the period, {i.measure or 'the measure'} {direction} "
                f"{abs(i.trend_pct):.0f}% from {i.trend_from} to {i.trend_to}."
            )

    if i.total is not None and n >= 2 and i.top_share is None:
        out.append(f"{n} rows, totalling {fmt_num(i.total, u)}.")

    return out


__all__ = ["TableInsights", "analyse_table", "to_num", "fmt_num"]
