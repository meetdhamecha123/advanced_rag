"""Executive-level Markdown → PDF rendering engine for report exports (Gmail / Slack / Drive).

Creates a stunning, publication-grade PDF report (header banner, executive summary,
clean grid tables with zebra striping, embedded vector charts, and professional footer)
matching the web dashboard design system.
"""
from __future__ import annotations

import functools
import io
import os
import re
from typing import Any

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
    indent = 4 + level * 6
    x0 = pdf.l_margin + indent
    mark_w = 6.0 if marker == "•" else 8.0
    pdf.set_x(x0)
    pdf.set_font(fam, "", 10)
    pdf.set_text_color(51, 65, 85)
    pdf.cell(mark_w, 5.2, _txt(marker, uni), new_x="RIGHT", new_y="TOP")
    avail = pdf.w - pdf.r_margin - (x0 + mark_w)
    pdf.multi_cell(avail, 5.2, _txt(text, uni), new_x="LMARGIN", new_y="NEXT")


def md_to_pdf(markdown_text: str, title: str = "Report") -> bytes:
    """Render Markdown into an executive-level, beautifully formatted PDF report."""
    try:
        from fpdf import FPDF
    except ImportError:
        raise RuntimeError("PDF generation library 'fpdf2' is missing. Run 'pip install fpdf2'.")

    class ExecutivePDF(FPDF):
        def header(self):
            if self.page_no() > 1:
                self.set_fill_color(30, 41, 59)
                self.rect(0, 0, self.w, 3, "F")
                self.set_font("DejaVu" if hasattr(self, "uni_active") and self.uni_active else "helvetica", "B", 8)
                self.set_text_color(100, 116, 139)
                self.text(self.l_margin, 15, _txt(title, getattr(self, "uni_active", False)).upper())
                self.set_draw_color(226, 232, 240)
                self.line(self.l_margin, 18, self.w - self.r_margin, 18)
                self.ln(8)

        def footer(self):
            self.set_y(-18)
            self.set_draw_color(226, 232, 240)
            self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
            self.set_font("DejaVu" if hasattr(self, "uni_active") and self.uni_active else "helvetica", "I", 8)
            self.set_text_color(148, 163, 184)
            self.text(self.l_margin, self.h - 10, "Synapse Analytics · Executive Data Report")
            self.text(self.w - self.r_margin - 20, self.h - 10, f"Page {self.page_no()}")

    pdf = ExecutivePDF(format="A4")
    pdf.set_auto_page_break(True, margin=20)
    pdf.set_margins(16, 16, 16)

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

    setattr(pdf, "uni_active", uni)
    pdf.add_page()

    # ── Executive Cover Banner ────────────────────────────────────────────────
    pdf.set_fill_color(30, 41, 59)  # Slate-900 / Navy
    pdf.rect(0, 0, pdf.w, 54, "F")
    pdf.set_fill_color(14, 165, 233)  # Sky-500 Accent Line
    pdf.rect(0, 54, pdf.w, 3, "F")

    pdf.set_xy(16, 14)
    pdf.set_font(fam, "B", 18)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(0, 10, _txt(title or "ANALYTICS REPORT", uni).upper(), new_x="LMARGIN", new_y="NEXT")

    pdf.set_x(16)
    pdf.set_font(fam, "", 9)
    pdf.set_text_color(186, 230, 253)
    from datetime import datetime
    now_str = datetime.now().strftime("%B %d, %Y")
    pdf.cell(0, 8, f"DATABASE REPORT · GENERATED {now_str.upper()} · SYNAPSE ANALYTICS", new_x="LMARGIN", new_y="NEXT")

    pdf.set_y(68)

    last_heading = title or ""
    heading_counter = 1

    for blk in _parse_blocks(markdown_text):
        kind = blk["type"]
        if kind == "heading":
            last_heading = blk["text"]
            pdf.ln(4)
            size = {1: 14, 2: 12, 3: 11}.get(blk["level"], 11)
            pdf.set_font(fam, "B", size)
            pdf.set_text_color(30, 41, 59)

            # Section number badge
            clean_head = _txt(blk["text"], uni)
            lbl = f"0{heading_counter}  {clean_head}" if blk["level"] <= 2 else clean_head
            if blk["level"] <= 2:
                heading_counter += 1

            pdf.multi_cell(0, size * 0.55, lbl, new_x="LMARGIN", new_y="NEXT")
            pdf.set_draw_color(226, 232, 240)
            pdf.set_line_width(0.5)
            y = pdf.get_y()
            pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
            pdf.ln(3)

        elif kind == "list":
            _list_item(pdf, fam, uni, blk["marker"], blk["text"], blk.get("level", 0))

        elif kind == "table":
            _render_styled_table(pdf, blk["header"], blk["rows"], fam, uni)
            _embed_chart(pdf, blk["header"], blk["rows"], last_heading)

        else:
            pdf.set_font(fam, "", 10)
            pdf.set_text_color(51, 65, 85)
            pdf.multi_cell(0, 5.0, _txt(blk["text"], uni), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(2)

    return bytes(pdf.output())


def _embed_chart(pdf, header: list[str], rows: list[list[str]], title: str = "") -> None:
    try:
        from app.utils.chart_image import render_chart_png
        png = render_chart_png(header, rows, title=_clean(title or ""))
        if not png:
            return
        pdf.set_x(pdf.l_margin)
        pdf.image(io.BytesIO(png), x=pdf.l_margin, w=pdf.epw)
        pdf.ln(4)
    except Exception:
        pass


def _render_styled_table(pdf, header: list[str], rows: list[list[str]], fam: str = "helvetica", uni: bool = False) -> None:
    """Render a clean grid table with dark header and alternating row striping."""
    data = ([header] if header else []) + rows
    if not data:
        return

    ncol = max(len(r) for r in data)
    avail_w = pdf.epw
    col_w = avail_w / max(ncol, 1)

    pdf.ln(2)
    pdf.set_font(fam, "B", 9)

    # Header Row
    if header:
        pdf.set_fill_color(30, 41, 59)  # Dark slate
        pdf.set_text_color(255, 255, 255)
        pdf.set_draw_color(51, 65, 85)
        pdf.set_line_width(0.3)
        for cell in header:
            t = _txt(cell, uni)
            pdf.cell(col_w, 7, t[:35], border=1, fill=True, align="L")
        pdf.ln()

    # Data Rows
    pdf.set_font(fam, "", 8.5)
    pdf.set_draw_color(226, 232, 240)

    for idx, r in enumerate(rows):
        # Alternating zebra background
        if idx % 2 == 0:
            pdf.set_fill_color(248, 250, 252)
        else:
            pdf.set_fill_color(255, 255, 255)
        pdf.set_text_color(51, 65, 85)

        for c_idx in range(ncol):
            val = r[c_idx] if c_idx < len(r) else ""
            t = _txt(val, uni)
            pdf.cell(col_w, 6, t[:40], border=1, fill=True, align="L")
        pdf.ln()

    pdf.set_x(pdf.l_margin)
    pdf.ln(3)
