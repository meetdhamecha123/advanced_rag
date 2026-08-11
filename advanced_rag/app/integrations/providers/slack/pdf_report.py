"""Markdown → PDF report engine for exports (Gmail / Slack / Drive).

Produces a publication-grade report: a themed cover, a KPI band, wrapped grid tables,
embedded charts, and a derived-insight callout under each table.

Three properties this file is responsible for, each of which was previously broken:

  1. **Nothing is cut.** Cells wrap to as many lines as they need; column widths are
     measured from content; long tables break across pages and repeat their header.
     The old renderer sliced every cell at 35–40 characters and clipped anything that
     didn't fit one fixed-height line, so exports silently lost data.
  2. **Reports don't all look the same.** The cover, heading treatment, table styling
     and accent come from `report_theme`, chosen from the report's own content and
     stable across re-exports.
  3. **A table is followed by what it means.** `report_insights` derives the leader,
     the concentration, the spread and the trend, so the reader gets analysis rather
     than a data dump.
"""
from __future__ import annotations

import functools
import io
import os
import re
from typing import Any

from app.utils.report_theme import ReportTheme, pick_theme

# ── Symbol maps for clean typography (no tofu, no '?' question marks) ─────────
_SUBST = {
    "•": "-", "–": "-", "—": "-", "‘": "'", "’": "'",
    "“": '"', "”": '"', "…": "...", "→": "->", "×": "x",
    "≈": "~", "™": "(TM)", "®": "(R)", "©": "(C)", "€": "EUR",
    "£": "GBP", "≥": ">=", "≤": "<=", "·": "-", "▸": "-", "★": "*",
    "✓": "[x]", "✗": "[ ]", "▲": "!",
}

_EMOJI_MAP = {
    "📊": "", "📈": "", "📉": "", "📋": "", "📝": "", "🗒": "", "📄": "", "🔢": "",
    "📌": "", "📎": "", "🗂": "", "📁": "", "🧾": "", "🔎": "", "🔍": "",
    "✅": "✓", "✔": "✓", "☑": "✓", "🟢": "✓", "👍": "✓",
    "❌": "✗", "⛔": "✗", "🔴": "✗", "🚫": "✗", "👎": "✗",
    "⚠": "▲", "❗": "!", "‼": "!", "❓": "?",
    "⭐": "★", "🌟": "★", "✨": "★", "🔥": "★", "🚀": "★", "💡": "", "🏆": "★",
    "🔑": "-", "📍": "-", "🔹": "-", "🔸": "-", "▪": "-", "▫": "-", "◦": "-", "‣": "-", "·": "-",
    "➡": "->", "👉": "->", "▶": "->", "➔": "->", "⇒": "->",
    "💰": "$", "💵": "$", "💲": "$",
}
_KEEP = set("•‣▸▹◦→←↑↓★☆✓✗▲▼◄►●○◆◇■□–—…·×✦")


def _sanitize_unicode(s: str) -> str:
    """Map emoji to clean symbols, drop variation selectors. Keeps text safe from tofu."""
    out: list[str] = []
    for ch in s:
        if ch in _EMOJI_MAP:
            out.append(_EMOJI_MAP[ch])
            continue
        o = ord(ch)
        if o == 0x200D or 0xFE00 <= o <= 0xFE0F or 0x1F3FB <= o <= 0x1F3FF:
            continue
        if o < 0x2500 or ch in _KEEP:
            out.append(ch)
            continue
    return "".join(out)


_BOLD = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_ORDERED = re.compile(r"^(\s*)(\d{1,3})[.)]\s+(.*)$")
_HR = re.compile(r"^\s*([-*_])\1{2,}\s*$")
_CITATION = re.compile(r"\[(?:Source\s*)?\d+(?:\s*,\s*\d+)*(?:\s*,\s*p\.\s*\d+)?\]")


def _clean(s: str) -> str:
    s = _BOLD.sub(lambda m: m.group(1) or m.group(2), s)
    s = _LINK.sub(r"\1 (\2)", s)
    return s


def _s(s: str) -> str:
    """latin-1-safe text fallback. Ignores unmapped unicode instead of producing '?'."""
    for k, v in _EMOJI_MAP.items():
        s = s.replace(k, v)
    for k, v in _SUBST.items():
        s = s.replace(k, v)
    return s.encode("latin-1", "ignore").decode("latin-1")


def _txt(s: str, uni: bool = False) -> str:
    c = _clean(s or "")
    return (_sanitize_unicode(c) if uni else _s(c)).strip()


@functools.lru_cache(maxsize=1)
def _font_paths() -> dict[str, str] | None:
    """Locate a sans AND a serif family.

    The serif is what makes the output read as a document rather than a printout:
    setting titles and section heads in a book face, against sans body copy, is the
    oldest trick in editorial design and the single biggest change here.
    """
    try:
        import matplotlib
        base = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")

        def p(name: str, fallback: str = "") -> str:
            f = os.path.join(base, name)
            return f if os.path.exists(f) else fallback

        reg = p("DejaVuSans.ttf")
        if not reg:
            return None
        return {
            "regular": reg,
            "bold": p("DejaVuSans-Bold.ttf", reg),
            "italic": p("DejaVuSans-Oblique.ttf", reg),
            "serif": p("DejaVuSerif.ttf", reg),
            "serif_bold": p("DejaVuSerif-Bold.ttf", p("DejaVuSerif.ttf", reg)),
            "serif_italic": p("DejaVuSerif-Italic.ttf", p("DejaVuSerif.ttf", reg)),
        }
    except Exception:
        return None


def _caps(pdf, text: str, size: float, spacing: float = 0.6) -> None:
    """Letter-spaced small caps for eyebrows and table heads.

    fpdf has no letter-spacing, so each glyph is placed individually. Worth the few
    lines: spaced caps are the strongest single cue that a label was designed rather
    than typed, and they replace the heavy filled header bars that made tables read
    as spreadsheet output.
    """
    x, y = pdf.get_x(), pdf.get_y()
    for ch in text:
        pdf.set_xy(x, y)
        pdf.cell(pdf.get_string_width(ch) + spacing, size * 0.5, ch,
                 new_x="LEFT", new_y="TOP")
        x += pdf.get_string_width(ch) + spacing
    pdf.set_xy(x, y)


def _is_table_row(line: str) -> bool:
    t = line.strip()
    return t.startswith("|") and t.count("|") >= 2


def _is_sep_row(line: str) -> bool:
    t = line.strip()
    return bool(t) and set(t) <= set("|:- ") and "-" in t


def _row_cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _parse_blocks(md: str) -> list[dict[str, Any]]:
    lines = (md or "").split("\n")
    blocks: list[dict[str, Any]] = []
    i, n = 0, len(lines)
    para: list[str] = []

    def flush_para():
        if para:
            blocks.append({"type": "para", "text": " ".join(para).strip()})
            para.clear()

    while i < n:
        ln = lines[i]
        if _is_table_row(ln) and i + 1 < n and _is_sep_row(lines[i + 1]):
            flush_para()
            raw = [ln]
            i += 1
            while i < n and (_is_table_row(lines[i]) or _is_sep_row(lines[i])):
                raw.append(lines[i]); i += 1
            parsed = [_row_cells(r) for r in raw if not _is_sep_row(r)]
            if parsed:
                ncol = max(len(r) for r in parsed)
                parsed = [r + [""] * (ncol - len(r)) for r in parsed]
                blocks.append({"type": "table", "header": parsed[0], "rows": parsed[1:]})
            continue
        h = _HEADING.match(ln)
        if h:
            flush_para()
            blocks.append({"type": "heading", "level": len(h.group(1)), "text": h.group(2).strip()})
            i += 1
            continue
        b = _BULLET.match(ln)
        if b:
            flush_para()
            level = min(len(b.group(1)) // 2, 3)
            blocks.append({"type": "list", "marker": "•", "level": level, "text": b.group(2).strip()})
            i += 1
            continue
        o = _ORDERED.match(ln)
        if o:
            flush_para()
            level = min(len(o.group(1)) // 2, 3)
            blocks.append({"type": "list", "marker": f"{o.group(2)}.", "level": level, "text": o.group(3).strip()})
            i += 1
            continue
        if _HR.match(ln) or not ln.strip():
            flush_para()
            i += 1
            continue
        para.append(ln.strip())
        i += 1
    flush_para()
    return blocks


# ── Cover treatments ─────────────────────────────────────────────────────────

def _draw_cover(pdf, th: ReportTheme, fam: str, uni: bool, title: str, subtitle: str, disp: str = '') -> None:
    """Paint the theme's cover and leave the cursor below it.

    Five genuinely different treatments — not one banner in five colours. This is the
    single biggest reason two reports stop looking like the same document.
    """
    disp = disp or fam
    W = pdf.w
    t = _txt(title or "Analytics Report", uni).upper()
    sub = _txt(subtitle, uni)

    if th.cover == "band":
        pdf.set_fill_color(*th.deep); pdf.rect(0, 0, W, 54, "F")
        pdf.set_fill_color(*th.accent); pdf.rect(0, 54, W, 3, "F")
        pdf.set_xy(16, 15); pdf.set_font(disp, "B", 19); pdf.set_text_color(255, 255, 255)
        pdf.multi_cell(W - 32, 9, t, new_x="LMARGIN", new_y="NEXT")
        pdf.set_x(16); pdf.set_font(fam, "", 8.5); pdf.set_text_color(200, 220, 240)
        pdf.cell(0, 7, sub, new_x="LMARGIN", new_y="NEXT")
        pdf.set_y(68)

    elif th.cover == "split":
        pdf.set_fill_color(*th.deep); pdf.rect(0, 0, W * 0.38, 62, "F")
        pdf.set_fill_color(*th.tint); pdf.rect(W * 0.38, 0, W * 0.62, 62, "F")
        pdf.set_xy(16, 22); pdf.set_font(disp, "B", 13); pdf.set_text_color(255, 255, 255)
        pdf.cell(W * 0.38 - 22, 8, "REPORT", new_x="LMARGIN", new_y="NEXT")
        pdf.set_xy(W * 0.38 + 10, 18); pdf.set_font(disp, "B", 17); pdf.set_text_color(*th.deep)
        pdf.multi_cell(W * 0.62 - 26, 8, t, new_x="LMARGIN", new_y="NEXT")
        pdf.set_x(W * 0.38 + 10); pdf.set_font(fam, "", 8.5); pdf.set_text_color(*th.muted)
        pdf.cell(0, 6, sub, new_x="LMARGIN", new_y="NEXT")
        pdf.set_y(74)

    elif th.cover == "rule":
        pdf.set_fill_color(*th.accent); pdf.rect(16, 16, W - 32, 4, "F")
        pdf.set_xy(16, 26); pdf.set_font(disp, "B", 22); pdf.set_text_color(*th.deep)
        pdf.multi_cell(W - 32, 10, t, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1); pdf.set_x(16); pdf.set_font(fam, "I", 9); pdf.set_text_color(*th.muted)
        pdf.multi_cell(W - 32, 5, sub, new_x="LMARGIN", new_y="NEXT")
        y = pdf.get_y() + 3
        pdf.set_draw_color(*th.rule); pdf.set_line_width(0.4); pdf.line(16, y, W - 16, y)
        pdf.set_y(y + 8)

    elif th.cover == "spine":
        pdf.set_fill_color(*th.accent); pdf.rect(0, 0, 9, pdf.h, "F")
        pdf.set_xy(20, 24); pdf.set_font(disp, "B", 20); pdf.set_text_color(*th.deep)
        pdf.multi_cell(W - 38, 9, t, new_x="LMARGIN", new_y="NEXT")
        pdf.set_x(20); pdf.set_font(fam, "", 8.5); pdf.set_text_color(*th.muted)
        pdf.multi_cell(W - 38, 5, sub, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(4)

    elif th.cover == "boxed":
        pdf.set_fill_color(*th.deep); pdf.rect(16, 14, W - 32, 46, "F")
        pdf.set_fill_color(*th.accent); pdf.rect(16, 14, 4, 46, "F")
        pdf.set_xy(26, 22); pdf.set_font(disp, "B", 18); pdf.set_text_color(255, 255, 255)
        pdf.multi_cell(W - 52, 8, t, new_x="LMARGIN", new_y="NEXT")
        pdf.set_x(26); pdf.set_font(fam, "", 8.5); pdf.set_text_color(230, 215, 190)
        pdf.cell(0, 6, sub, new_x="LMARGIN", new_y="NEXT")
        pdf.set_y(72)

    else:  # minimal_rule
        pdf.set_xy(16, 22); pdf.set_font(disp, "B", 21); pdf.set_text_color(*th.deep)
        pdf.multi_cell(W - 32, 10, t, new_x="LMARGIN", new_y="NEXT")
        pdf.set_x(16); pdf.set_font(fam, "", 8.5); pdf.set_text_color(*th.muted)
        pdf.multi_cell(W - 32, 5, sub, new_x="LMARGIN", new_y="NEXT")
        y = pdf.get_y() + 4
        pdf.set_draw_color(*th.accent); pdf.set_line_width(1.4)
        pdf.line(16, y, 16 + 34, y)
        pdf.set_line_width(0.3); pdf.set_draw_color(*th.rule)
        pdf.line(16 + 36, y, W - 16, y)
        pdf.set_y(y + 8)


def _draw_heading(pdf, th: ReportTheme, fam: str, uni: bool, text: str, level: int, number: int, disp: str = '') -> None:
    disp = disp or fam
    """Theme-specific section heading. Keeps a widow-guard so a heading never ends a page."""
    if pdf.get_y() > pdf.h - 46:
        pdf.add_page()
    pdf.ln(4)
    size = {1: 14.5, 2: 12.5, 3: 11}.get(level, 10.5)
    label = _txt(text, uni)

    if th.heading == "numbered" and level <= 2:
        pdf.set_font(disp, "B", size)
        pdf.set_text_color(*th.accent)
        num = f"{number:02d}"
        w = pdf.get_string_width(num) + 3
        pdf.cell(w, size * 0.6, num, new_x="RIGHT", new_y="TOP")
        pdf.set_text_color(*th.deep)
        pdf.multi_cell(0, size * 0.6, label, new_x="LMARGIN", new_y="NEXT")
    elif th.heading == "tab" and level <= 2:
        y = pdf.get_y()
        pdf.set_fill_color(*th.accent)
        pdf.rect(pdf.l_margin, y + 1, 3, size * 0.55, "F")
        pdf.set_x(pdf.l_margin + 6)
        pdf.set_font(disp, "B", size); pdf.set_text_color(*th.deep)
        pdf.multi_cell(0, size * 0.6, label, new_x="LMARGIN", new_y="NEXT")
    elif th.heading == "rule" and level <= 2:
        pdf.set_font(disp, "B", size); pdf.set_text_color(*th.deep)
        pdf.multi_cell(0, size * 0.6, label.upper(), new_x="LMARGIN", new_y="NEXT")
        y = pdf.get_y() + 1
        pdf.set_draw_color(*th.accent); pdf.set_line_width(0.9)
        pdf.line(pdf.l_margin, y, pdf.l_margin + 26, y)
    else:
        pdf.set_font(disp, "B", size); pdf.set_text_color(*th.deep)
        pdf.multi_cell(0, size * 0.6, label, new_x="LMARGIN", new_y="NEXT")

    if th.heading in ("numbered", "plain") and level <= 2:
        y = pdf.get_y() + 1
        pdf.set_draw_color(*th.rule); pdf.set_line_width(0.4)
        pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
    pdf.ln(3.5)


# ── Tables ───────────────────────────────────────────────────────────────────

_NUMERIC_CELL = re.compile(r"^[-+(]?[\d,]+\.?\d*\s*[%)]?$|^[$€₹£]\s?[-+]?[\d,]+\.?\d*[KkMmBb]?$")
_TIMESTAMP_CELL = re.compile(r"^(\d{4}-\d{2}-\d{2})[T ]00:00(:00)?(\.0+)?Z?$")


def _looks_numeric(s: str) -> bool:
    t = str(s or "").strip()
    return bool(t) and bool(_NUMERIC_CELL.match(t.replace(" ", "")))


def _display_cell(s: str) -> str:
    """Tidy a value for display without changing what it means.

    SQL date columns arrive as '2024-03-01T00:00:00'. The midnight component is an
    artefact of the column type, carries no information, and costs a third of the
    column width — so it is dropped. Any timestamp with a real time is left alone.
    """
    t = str(s or "").strip()
    m = _TIMESTAMP_CELL.match(t)
    return m.group(1) if m else t


def _column_widths(pdf, header, rows, fam, uni, avail):
    """Size columns from their CONTENT rather than dividing the page evenly.

    Equal widths waste space on a 3-character column and starve a long text column,
    which is what forced the old truncation. Widths are proportional to the widest
    realistic content, then clamped so no single column can crowd the rest out.
    """
    ncol = max(len(header) if header else 0, max((len(r) for r in rows), default=0))
    if ncol == 0:
        return []

    natural = []
    longest_word = []
    head_widths = []
    for ci in range(ncol):
        # Header width must be measured AS RENDERED: uppercase, and letter-spaced by
        # `_caps`. Measuring the plain string underestimates it by ~25% and adjacent
        # headers then overlap into each other.
        head_w = 0.0
        if header and ci < len(header):
            pdf.set_font(fam, "B", 7.4)
            label = _txt(header[ci], uni).upper()
            head_w = sum(pdf.get_string_width(c) + 0.6 for c in label) + 4
        head_widths.append(head_w)

        # Body measured at the size rows actually render at.
        pdf.set_font(fam, "", 8.8)
        widths = [
            pdf.get_string_width(_txt(_display_cell(r[ci]), uni)) + 5
            for r in rows[:120] if ci < len(r)
        ]
        widths.sort()
        body_w = widths[int(len(widths) * 0.92)] if widths else 0.0

        # The widest single WORD in the column. A column narrower than this forces a
        # mid-word break ("Electronic / s"), which looks like a bug rather than a wrap.
        word_w = 0.0
        for r in rows[:120]:
            if ci >= len(r):
                continue
            for w in _txt(_display_cell(r[ci]), uni).split():
                word_w = max(word_w, pdf.get_string_width(w) + 5)
        longest_word.append(word_w)
        natural.append(max(head_w, body_w, 14.0))

    total = sum(natural) or 1.0
    if total <= avail:
        # Distribute the slack proportionally so the table still fills the page width.
        extra = (avail - total) / ncol
        return [w + extra for w in natural]

    # Over-wide: scale down, but never below what the column's longest single word
    # needs. Squeezing past that produces "Electronic / s", which reads as breakage
    # rather than as wrapping. Prose columns absorb the shortfall by wrapping between
    # words, which is what wrapping is for.
    # A column can never be narrower than its own header: headers are a single
    # non-wrapping line, so a too-narrow column makes adjacent headers overlap
    # ("CATEGOR" running into "TOTAL REVENUE") rather than wrap.
    floors = [
        min(max(16.0, longest_word[i], head_widths[i]), avail / max(ncol, 1) * 1.9)
        for i in range(ncol)
    ]
    scaled = [max(floors[i], natural[i] * avail / total) for i in range(ncol)]

    over = sum(scaled) - avail
    if over > 0:
        # Reclaim only from columns with slack above their own floor.
        for _ in range(4):
            flexible = [i for i in range(ncol) if scaled[i] > floors[i] + 1]
            if not flexible or over <= 0.5:
                break
            slack = sum(scaled[i] - floors[i] for i in flexible)
            if slack <= 0:
                break
            take = min(over, slack)
            for i in flexible:
                scaled[i] -= take * ((scaled[i] - floors[i]) / slack)
            over = sum(scaled) - avail
    return scaled


def _wrap_cell(pdf, text: str, width: float) -> list[str]:
    """Break a cell into lines that fit `width`. Long unbroken tokens are split rather
    than allowed to overflow — losing a character is better than losing the column."""
    words = (text or "").split()
    if not words:
        return [""]
    lines, cur = [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if pdf.get_string_width(trial) <= width - 3:
            cur = trial
            continue
        if cur:
            lines.append(cur)
        while pdf.get_string_width(w) > width - 3 and len(w) > 1:
            cut = max(1, int(len(w) * (width - 3) / max(pdf.get_string_width(w), 0.1)))
            lines.append(w[:cut])
            w = w[cut:]
        cur = w
    if cur:
        lines.append(cur)
    return lines or [""]


def _render_table(pdf, th: ReportTheme, header, rows, fam, uni, serif: str = "") -> None:
    """Editorial table: hairline rules, no vertical lines, no zebra fill.

    This is the change that stops the export looking like a printout. A boxed grid
    with a dark header bar and alternating grey rows is spreadsheet styling — it is
    what a program produces when nobody designed it. Published tables use horizontal
    rules only, letter-spaced caps for the head, and generous row leading; the eye
    tracks along a row without needing a box drawn around every cell.

    Every row is still rendered in full — nothing is sliced.
    """
    if not header and not rows:
        return
    avail = pdf.epw
    widths = _column_widths(pdf, header, rows, fam, uni, avail)
    ncol = len(widths)
    if ncol == 0:
        return

    line_h = 4.8
    pad_y = 2.6          # generous leading — the other half of "designed, not printed"
    numeric_col = [
        sum(1 for r in rows[:40] if ci < len(r) and _looks_numeric(r[ci])) >= max(1, min(len(rows), 40) * 0.6)
        for ci in range(ncol)
    ]

    def draw_header():
        if not header:
            return
        head_color = th.accent if th.table_head == "accent" else th.muted
        pdf.set_font(fam, "B", 7.4)
        y0 = pdf.get_y()

        # Rule above the header — the top edge of the table.
        pdf.set_draw_color(*th.deep); pdf.set_line_width(0.55)
        pdf.line(pdf.l_margin, y0, pdf.w - pdf.r_margin, y0)

        x = pdf.l_margin
        pdf.set_text_color(*head_color)
        for ci in range(ncol):
            label = _txt(header[ci], uni).upper() if ci < len(header) else ""
            if numeric_col[ci]:
                # Right-align by measuring the spaced width first.
                w = sum(pdf.get_string_width(c) + 0.6 for c in label)
                pdf.set_xy(x + widths[ci] - w - 2.0, y0 + 2.6)
            else:
                pdf.set_xy(x + 1.0, y0 + 2.6)
            _caps(pdf, label, 7.4)
            x += widths[ci]

        y1 = y0 + 7.6
        pdf.set_draw_color(*th.rule); pdf.set_line_width(0.35)
        pdf.line(pdf.l_margin, y1, pdf.w - pdf.r_margin, y1)
        pdf.set_y(y1 + 1.0)

    pdf.ln(2.0)
    draw_header()

    pdf.set_font(fam, "", 8.8)
    for idx, r in enumerate(rows):
        cells = [_wrap_cell(pdf, _txt(_display_cell(r[ci]), uni) if ci < len(r) else "", widths[ci])
                 for ci in range(ncol)]
        h = max(len(c) for c in cells) * line_h + pad_y

        # Page break BEFORE drawing, and repeat the header so a continued table is
        # still readable — a headerless continuation is a common export failure.
        if pdf.get_y() + h > pdf.h - pdf.b_margin:
            pdf.add_page()
            draw_header()
            pdf.set_font(fam, "", 8.8)

        y0, x = pdf.get_y(), pdf.l_margin
        pdf.set_text_color(*th.ink)
        for ci in range(ncol):
            align = "R" if numeric_col[ci] else "L"
            pdf.set_xy(x + (0 if align == "L" else 0) + 1.0, y0 + pad_y * 0.45)
            for ln in cells[ci]:
                pdf.cell(widths[ci] - 2.0, line_h, ln, align=align, new_x="LEFT", new_y="NEXT")
                pdf.set_x(x + 1.0)
            x += widths[ci]

        # Hairline BETWEEN rows only — no box, no fill.
        y_end = y0 + h
        if idx < len(rows) - 1:
            pdf.set_draw_color(*th.rule); pdf.set_line_width(0.15)
            pdf.line(pdf.l_margin, y_end, pdf.w - pdf.r_margin, y_end)
        pdf.set_y(y_end)

    # Closing rule — the bottom edge.
    pdf.set_draw_color(*th.deep); pdf.set_line_width(0.55)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.set_x(pdf.l_margin)
    pdf.ln(4.0)


def _render_insight_box(pdf, th: ReportTheme, fam: str, uni: bool, notes: list[str]) -> None:
    """The drill-down callout under a table — what the numbers actually say."""
    if not notes:
        return
    pdf.set_font(fam, "", 8.6)
    # One observation per bullet. Concatenating them into a single paragraph (the old
    # behaviour) buried three separate findings in a wall of text.
    wrapped: list[list[str]] = [
        _wrap_cell(pdf, _txt(n, uni), pdf.epw - 16) for n in notes
    ]
    total_lines = sum(len(w) for w in wrapped)
    h = total_lines * 4.6 + len(wrapped) * 1.2 + 7.5

    if pdf.get_y() + h > pdf.h - pdf.b_margin:
        pdf.add_page()

    y0 = pdf.get_y()
    pdf.set_fill_color(*th.tint)
    pdf.rect(pdf.l_margin, y0, pdf.epw, h, "F")
    pdf.set_fill_color(*th.accent)
    pdf.rect(pdf.l_margin, y0, 2.2, h, "F")

    pdf.set_xy(pdf.l_margin + 7, y0 + 2.6)
    pdf.set_font(fam, "B", 6.8)
    pdf.set_text_color(*th.accent)
    pdf.cell(pdf.epw - 12, 3.4, _txt("WHAT THIS SHOWS", uni), new_x="LEFT", new_y="NEXT")

    y = y0 + 7.0
    pdf.set_font(fam, "", 8.6)
    pdf.set_text_color(*th.ink)
    for lines in wrapped:
        pdf.set_xy(pdf.l_margin + 7, y)
        pdf.set_text_color(*th.accent)
        pdf.cell(3.2, 4.6, "-", new_x="RIGHT", new_y="TOP")
        pdf.set_text_color(*th.ink)
        for ln in lines:
            pdf.set_x(pdf.l_margin + 10.6)
            pdf.cell(pdf.epw - 18, 4.6, ln, new_x="LEFT", new_y="NEXT")
        y += len(lines) * 4.6 + 1.2
    pdf.set_y(y0 + h)
    pdf.ln(3)


def _render_kpis(pdf, th: ReportTheme, fam: str, uni: bool, kpis: list[tuple[str, str]]) -> None:
    """A scorecard band across the top — the headline figures, before the detail."""
    if not kpis:
        return
    kpis = kpis[:4]
    gap = 4.0
    w = (pdf.epw - gap * (len(kpis) - 1)) / len(kpis)
    y0 = pdf.get_y()
    h = 20.0
    x = pdf.l_margin
    for label, value in kpis:
        pdf.set_fill_color(*th.tint)
        pdf.set_draw_color(*th.rule); pdf.set_line_width(0.3)
        pdf.rect(x, y0, w, h, "FD")
        pdf.set_fill_color(*th.accent); pdf.rect(x, y0, w, 1.6, "F")
        pdf.set_xy(x + 3, y0 + 3.4)
        pdf.set_font(fam, "", 7.2); pdf.set_text_color(*th.muted)
        pdf.cell(w - 6, 3.6, _txt(label, uni).upper()[:34], new_x="LEFT", new_y="NEXT")
        pdf.set_xy(x + 3, y0 + 8.6)
        pdf.set_font(fam, "B", 13); pdf.set_text_color(*th.deep)
        pdf.cell(w - 6, 8, _txt(value, uni)[:18], new_x="LEFT", new_y="NEXT")
        x += w + gap
    pdf.set_y(y0 + h + 5)


def _embed_chart(pdf, th: ReportTheme, header, rows, title: str = "") -> None:
    try:
        from app.utils.chart_image import render_chart_png, is_chartable
        if not is_chartable(header, rows):
            return
        png = render_chart_png(header, rows, title=_clean(title or ""))
        if not png:
            return
        # Keep the chart whole: if it won't fit in the remaining space, start a page
        # rather than let fpdf split the image across the break.
        if pdf.get_y() > pdf.h - 92:
            pdf.add_page()
        pdf.set_x(pdf.l_margin)
        pdf.image(io.BytesIO(png), x=pdf.l_margin, w=pdf.epw)
        pdf.ln(4)
    except Exception:
        pass


def md_to_pdf(markdown_text: str, title: str = "Report") -> bytes:
    """Render Markdown into a themed, complete, publication-grade PDF report."""
    try:
        from fpdf import FPDF
    except ImportError:
        raise RuntimeError("PDF generation library 'fpdf2' is missing. Run 'pip install fpdf2'.")

    from datetime import datetime
    from app.utils.report_insights import analyse_table, fmt_num

    th = pick_theme(title, markdown_text)
    blocks = _parse_blocks(markdown_text)

    class ReportPDF(FPDF):
        def header(self):
            if self.page_no() > 1:
                if th.accent_bar:
                    self.set_fill_color(*th.accent)
                    self.rect(0, 0, 6, self.h, "F")
                self.set_font(self.fam, "B", 7.5)
                self.set_text_color(*th.muted)
                self.text(self.l_margin, 12, _txt(title, self.uni).upper()[:70])
                self.set_draw_color(*th.rule); self.set_line_width(0.3)
                self.line(self.l_margin, 15, self.w - self.r_margin, 15)
                self.set_y(22)

        def footer(self):
            self.set_y(-15)
            self.set_draw_color(*th.rule); self.set_line_width(0.3)
            self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
            self.set_font(self.fam, "I", 7.5)
            self.set_text_color(*th.muted)
            self.text(self.l_margin, self.h - 9, "Synapse Analytics")
            self.text(self.w - self.r_margin - 16, self.h - 9, f"Page {self.page_no()}")

    pdf = ReportPDF(format="A4")
    pdf.set_auto_page_break(True, margin=20)
    pdf.set_margins(19, 18, 19)

    fonts = _font_paths()
    fam, uni, serif = "helvetica", False, "helvetica"
    if fonts:
        try:
            pdf.add_font("DejaVu", "", fonts["regular"])
            pdf.add_font("DejaVu", "B", fonts["bold"])
            pdf.add_font("DejaVu", "I", fonts["italic"])
            fam, uni = "DejaVu", True
            try:
                pdf.add_font("DejaVuSerif", "", fonts["serif"])
                pdf.add_font("DejaVuSerif", "B", fonts["serif_bold"])
                pdf.add_font("DejaVuSerif", "I", fonts["serif_italic"])
                serif = "DejaVuSerif"
            except Exception:
                serif = fam            # serif missing → degrade to sans, not to crash
        except Exception:
            fam, uni, serif = "helvetica", False, "helvetica"
    # The display face for covers and headings. Sans-led themes deliberately keep the
    # body face so the contrast is weight and spacing rather than a second family.
    disp = serif if (th.display == "serif" and serif) else fam
    pdf.fam, pdf.uni = fam, uni

    pdf.add_page()

    tables = [b for b in blocks if b["type"] == "table"]
    subtitle = (
        f"{len(tables)} data table{'s' if len(tables) != 1 else ''} · "
        f"generated {datetime.now().strftime('%B %d, %Y')} · Synapse Analytics"
        if tables else
        f"Generated {datetime.now().strftime('%B %d, %Y')} · Synapse Analytics"
    )
    _draw_cover(pdf, th, fam, uni, title, subtitle, disp)

    # ── KPI band, derived from the report's own tables ───────────────────────
    kpis: list[tuple[str, str]] = []
    seen_measures: set[str] = set()
    for blk in tables[:6]:
        ins = analyse_table(blk["header"], blk["rows"])
        if ins.total is None or not ins.measure:
            continue
        key = ins.measure.strip().lower()
        if key in seen_measures:
            continue          # two tables of the same measure → one KPI, not two
        seen_measures.add(key)
        # "Total" + "Total Revenue" produced "TOTAL TOTAL REVENUE". Only prefix when
        # the measure doesn't already say it.
        label = ins.measure if re.match(r"^\s*total\b", ins.measure, re.I) else f"Total {ins.measure}"
        kpis.append((label, fmt_num(ins.total, ins.unit)))
        if len(kpis) >= 4:
            break
    if kpis:
        _render_kpis(pdf, th, fam, uni, kpis)

    heading_no = 1
    last_heading = title or ""
    printed_body = False

    for blk in blocks:
        kind = blk["type"]
        if kind == "heading":
            last_heading = blk["text"]
            # Skip a leading H1 that just repeats the cover title — the document would
            # otherwise open by stating its own name twice.
            if (
                not printed_body
                and blk["level"] == 1
                and _txt(blk["text"], uni).strip().lower() == _txt(title or "", uni).strip().lower()
            ):
                continue
            _draw_heading(pdf, th, fam, uni, blk["text"], blk["level"], heading_no, disp)
            printed_body = True
            if blk["level"] <= 2:
                heading_no += 1

        elif kind == "list":
            indent = 4 + blk.get("level", 0) * 6
            x0 = pdf.l_margin + indent
            pdf.set_x(x0)
            pdf.set_font(fam, "", 9.5)
            pdf.set_text_color(*th.accent)
            mark_w = 5.0 if blk["marker"] == "•" else 7.0
            pdf.cell(mark_w, 5.0, _txt(blk["marker"], uni), new_x="RIGHT", new_y="TOP")
            pdf.set_text_color(*th.ink)
            pdf.multi_cell(pdf.w - pdf.r_margin - (x0 + mark_w), 5.0,
                           _txt(blk["text"], uni), new_x="LMARGIN", new_y="NEXT")

        elif kind == "table":
            _render_table(pdf, th, blk["header"], blk["rows"], fam, uni, serif)
            ins = analyse_table(blk["header"], blk["rows"])
            _render_insight_box(pdf, th, fam, uni, ins.notes)
            _embed_chart(pdf, th, blk["header"], blk["rows"], last_heading)

        else:
            pdf.set_font(fam, "", 9.8)
            pdf.set_text_color(*th.ink)
            body = _CITATION.sub("", blk["text"])   # citations are noise in an export
            pdf.multi_cell(0, 5.0, _txt(body, uni), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(2)

    return bytes(pdf.output())
