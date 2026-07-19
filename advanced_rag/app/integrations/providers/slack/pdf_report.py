"""Markdown → PDF rendering for "send it as a PDF" requests.

Turns the agent's full Markdown answer into a clean, professional PDF (title, headings,
real bullet/numbered lists, tables + charts) with fpdf2 — a pure-Python lib (no system deps).

Fonts: we register the DejaVuSans TTFs that ship with matplotlib (always present here, since
the chart embed uses matplotlib), which give FULL Unicode — so real "•" bullets, "→" arrows,
"✓/✗/★/▸" professional symbols and proper "—/'/'" punctuation render instead of "?" tofu.
Colour emoji (📊🚀✅…) have no vector glyph in any embeddable font, so they're mapped to a
clean monochrome equivalent (✅→✓, 📊→▸, ⭐→★, ⚠️→▲, ❌→✗ …) and any leftover emoji is dropped
— this is what a "classic professional report" looks like, and it kills the "?? Data notes:"
tofu the core-font path produced. If the TTFs can't be found we fall back to latin-1 helvetica.
"""
from __future__ import annotations

import functools
import os
import re
from typing import Any

# ── Fallback (core-font) sanitisation: Unicode punctuation → ASCII ───────────────────
_SUBST = {
    "•": "-", "–": "-", "—": "-", "‘": "'", "’": "'",
    "“": '"', "”": '"', "…": "...", "→": "->", "×": "x",
    "≈": "~", "™": "(TM)", "®": "(R)", "©": "(C)", "€": "EUR",
    "£": "GBP", "≥": ">=", "≤": "<=", "·": "-", "▸": "-", "★": "*",
    "✓": "[x]", "✗": "[ ]", "▲": "!",
}

# Colour/pictographic emoji → a monochrome symbol DejaVu can actually draw (professional look).
_EMOJI_MAP = {
    "📊": "▸", "📈": "▸", "📉": "▸", "📋": "▸", "📝": "▸", "🗒": "▸", "📄": "▸", "🔢": "▸",
    "📌": "▸", "📎": "▸", "🗂": "▸", "📁": "▸", "🧾": "▸", "🔎": "▸", "🔍": "▸",
    "✅": "✓", "✔": "✓", "☑": "✓", "🟢": "✓", "👍": "✓",
    "❌": "✗", "⛔": "✗", "🔴": "✗", "🚫": "✗", "👎": "✗",
    "⚠": "▲", "❗": "!", "‼": "!", "❓": "?",
    "⭐": "★", "🌟": "★", "✨": "★", "🔥": "★", "🚀": "★", "💡": "★", "🏆": "★",
    "🔑": "•", "📍": "•", "🔹": "•", "🔸": "•", "▪": "•", "▫": "•", "◦": "•", "‣": "•", "·": "•",
    "➡": "→", "👉": "→", "▶": "▸", "➔": "→", "⇒": "→",
    "💰": "$", "💵": "$", "💲": "$",
}
# Professional symbols we deliberately keep (they're >= U+2500, so must be whitelisted below).
_KEEP = set("•‣▸▹◦→←↑↓★☆✓✗▲▼◄►●○◆◇■□–—…·×✦")


def _sanitize_unicode(s: str) -> str:
    """Map emoji→pro symbol, strip variation-selectors/skin-tones/leftover emoji. Keeps normal
    text + our whitelisted symbols so a Unicode font renders everything (no tofu, no '?')."""
    out: list[str] = []
    for ch in s:
        if ch in _EMOJI_MAP:
            out.append(_EMOJI_MAP[ch])
            continue
        o = ord(ch)
        if o == 0x200D or 0xFE00 <= o <= 0xFE0F or 0x1F3FB <= o <= 0x1F3FF:
            continue  # ZWJ, variation selectors, skin-tone modifiers
        if o < 0x2500 or ch in _KEEP:
            out.append(ch)   # normal text / arrows / whitelisted pro symbols
            continue
        # Anything else >= U+2500 (emoji, pictographs, dingbats we can't guarantee) → drop.
    return "".join(out)


_BOLD = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_ORDERED = re.compile(r"^(\s*)(\d{1,3})[.)]\s+(.*)$")
_HR = re.compile(r"^\s*([-*_])\1{2,}\s*$")


def _clean(s: str) -> str:
    """Strip Markdown emphasis + links → plain text."""
    s = _BOLD.sub(lambda m: m.group(1) or m.group(2), s)
    s = _LINK.sub(r"\1 (\2)", s)
    return s


def _s(s: str) -> str:
    """latin-1-safe text for fpdf core fonts (fallback path only)."""
    for k, v in _SUBST.items():
        s = s.replace(k, v)
    return s.encode("latin-1", "replace").decode("latin-1")


def _txt(s: str, uni: bool = False) -> str:
    """Clean Markdown, then make the text safe for the active font (Unicode or latin-1)."""
    c = _clean(s or "")
    return (_sanitize_unicode(c) if uni else _s(c)).strip()


@functools.lru_cache(maxsize=1)
def _font_paths() -> dict[str, str] | None:
    """Locate the DejaVuSans TTFs bundled with matplotlib (always present — the chart embed
    imports matplotlib). Returns {'regular','bold','italic'} or None if unavailable."""
    try:
        import matplotlib
        base = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
        reg = os.path.join(base, "DejaVuSans.ttf")
        if not os.path.exists(reg):
            return None
        bold = os.path.join(base, "DejaVuSans-Bold.ttf")
        ital = os.path.join(base, "DejaVuSans-Oblique.ttf")
        return {
            "regular": reg,
            "bold": bold if os.path.exists(bold) else reg,
            "italic": ital if os.path.exists(ital) else reg,
        }
    except Exception:
        return None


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


def _list_item(pdf, fam: str, uni: bool, marker: str, text: str, level: int) -> None:
    """One bullet / numbered item with a hanging indent (wrapped lines align under the text)."""
    indent = 3 + level * 6
    x0 = pdf.l_margin + indent
    mark_w = 5.5 if marker == "•" else 7.0
    pdf.set_x(x0)
    pdf.set_font(fam, "", 11)
    pdf.cell(mark_w, 5.6, _txt(marker, uni), new_x="RIGHT", new_y="TOP")
    avail = pdf.w - pdf.r_margin - (x0 + mark_w)
    pdf.multi_cell(avail, 5.6, _txt(text, uni), new_x="LMARGIN", new_y="NEXT")


def md_to_pdf(markdown_text: str, title: str = "Report") -> bytes:
    """Render Markdown to a PDF and return the bytes."""
    from fpdf import FPDF  # local import so the module loads even if fpdf2 is absent

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(True, margin=15)
    pdf.set_margins(15, 15, 15)
    pdf.add_page()

    # Register a Unicode font (real bullets + professional symbols); else fall back to core.
    fonts = _font_paths()
    uni = False
    fam = "helvetica"
    if fonts:
        try:
            pdf.add_font("DejaVu", "", fonts["regular"])
            pdf.add_font("DejaVu", "B", fonts["bold"])
            pdf.add_font("DejaVu", "I", fonts["italic"])
            fam, uni = "DejaVu", True
        except Exception:
            fam, uni = "helvetica", False

    # Title band
    pdf.set_font(fam, "B", 20)
    pdf.set_text_color(24, 24, 60)
    pdf.multi_cell(0, 9, _txt(title or "Report", uni), new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.ln(1)
    pdf.set_draw_color(200, 202, 214)
    pdf.set_line_width(0.4)
    y = pdf.get_y()
    pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
    pdf.ln(4)

    last_heading = title or ""
    for blk in _parse_blocks(markdown_text):
        kind = blk["type"]
        if kind == "heading":
            last_heading = blk["text"]
            size = {1: 15, 2: 13, 3: 12}.get(blk["level"], 11)
            pdf.ln(1.5)
            pdf.set_font(fam, "B", size)
            pdf.set_text_color(30, 30, 70)
            pdf.multi_cell(0, size * 0.55, _txt(blk["text"], uni), new_x="LMARGIN", new_y="NEXT")
            pdf.set_text_color(0, 0, 0)
            pdf.ln(0.5)
        elif kind == "list":
            _list_item(pdf, fam, uni, blk["marker"], blk["text"], blk.get("level", 0))
        elif kind == "table":
            _render_table(pdf, blk["header"], blk["rows"], fam, uni)
            _embed_chart(pdf, blk["header"], blk["rows"], last_heading)   # real chart under the table
        else:  # paragraph
            pdf.set_font(fam, "", 11)
            pdf.multi_cell(0, 5.6, _txt(blk["text"], uni), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)

    return bytes(pdf.output())


def _embed_chart(pdf, header: list[str], rows: list[list[str]], title: str = "") -> None:
    """Render a REAL chart from the table's data and embed it under the table (if chartable).
    Never raises — a chart failure must not break the PDF."""
    try:
        import io as _io
        from app.utils.chart_image import render_chart_png
        png = render_chart_png(header, rows, title=_clean(title or ""))
        if not png:
            return
        pdf.set_x(pdf.l_margin)
        pdf.image(_io.BytesIO(png), x=pdf.l_margin, w=pdf.epw)   # full content width, auto height
        pdf.ln(3)
    except Exception:
        pass


def _render_table(pdf, header: list[str], rows: list[list[str]], fam: str = "helvetica", uni: bool = False) -> None:
    """Render a table with fpdf2's table API; fall back to aligned text on any API mismatch."""
    data = ([header] if header else []) + rows
    if not data:
        return
    pdf.ln(1)
    try:
        pdf.set_font(fam, "", 9)
        with pdf.table(line_height=5, text_align="LEFT") as table:
            for r in data:
                trow = table.row()
                for cell in r:
                    trow.cell(_txt(cell, uni))
        pdf.set_x(pdf.l_margin)
        pdf.ln(2)
    except Exception:
        # Older/newer fpdf2 table API → aligned monospace fallback (still preserves data).
        ncol = max(len(r) for r in data)
        norm = [[_txt(c, uni) for c in r] + [""] * (ncol - len(r)) for r in data]
        widths = [min(28, max(len(r[i]) for r in norm)) for i in range(ncol)]
        pdf.set_font("courier", "", 8)
        for r in norm:
            line = "  ".join((r[i][:widths[i]]).ljust(widths[i]) for i in range(ncol))
            pdf.multi_cell(0, 4.5, _s(line), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(fam, "", 11)
        pdf.ln(2)
