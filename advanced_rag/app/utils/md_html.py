"""Markdown → styled HTML for beautiful emails.

Gmail (and most mail clients) render HTML, not Markdown — so sending the agent's raw
Markdown shows literal ``**bold**`` / ``| tables |``. This converts a full Markdown answer
to clean HTML with INLINE styles (email clients strip <style> blocks), giving real headings,
bold, links, bulleted lists, and proper bordered tables.

Pure module, never raises: ``md_to_html`` falls back to <pre> on any error so an email is
always sendable.
"""
from __future__ import annotations

import html as _html
import re

_BOLD = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_CODE = re.compile(r"`([^`]+)`")
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_HR = re.compile(r"^\s*([-*_])\1{2,}\s*$")


def _inline(s: str) -> str:
    s = _html.escape(s, quote=False)
    s = _BOLD.sub(lambda m: f"<strong>{m.group(1) or m.group(2)}</strong>", s)
    s = _CODE.sub(r'<code style="background:#eef2f7;padding:1px 5px;border-radius:4px;'
                  r'font-family:ui-monospace,Consolas,monospace;font-size:90%">\1</code>', s)
    s = _LINK.sub(r'<a href="\2" style="color:#4f46e5;text-decoration:none">\1</a>', s)
    return s


def _is_table_row(line: str) -> bool:
    t = line.strip()
    return t.startswith("|") and t.count("|") >= 2


def _is_sep(line: str) -> bool:
    t = line.strip()
    return bool(t) and set(t) <= set("|:- ") and "-" in t


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _table_html(block: list[str]) -> str:
    rows = [_cells(l) for l in block if not _is_sep(l)]
    if not rows:
        return ""
    ncol = max(len(r) for r in rows)
    rows = [r + [""] * (ncol - len(r)) for r in rows]
    head, body = rows[0], rows[1:]
    th = ("<tr>" + "".join(
        f'<th style="text-align:left;padding:8px 12px;background:#f4f6fb;border:1px solid #e2e8f0;'
        f'font-size:13px;color:#334155">{_inline(c)}</th>' for c in head) + "</tr>")
    trs = "".join(
        "<tr>" + "".join(
            f'<td style="padding:8px 12px;border:1px solid #e8edf3;font-size:13px;'
            f'color:#1f2937;vertical-align:top">{_inline(c)}</td>' for c in r) + "</tr>"
        for r in body)
    return (
        '<table cellspacing="0" cellpadding="0" style="border-collapse:collapse;width:100%;'
        f'margin:12px 0;border:1px solid #e2e8f0;border-radius:6px;overflow:hidden">'
        f"<thead>{th}</thead><tbody>{trs}</tbody></table>")


def md_to_html(markdown_text: str, title: str = "") -> str:
    """Convert Markdown → a full, inline-styled HTML document for an email body."""
    try:
        lines = (markdown_text or "").split("\n")
        out: list[str] = []
        i, n = 0, len(lines)
        bullets: list[str] = []

        def flush_bullets() -> None:
            if bullets:
                out.append(
                    '<ul style="margin:8px 0;padding-left:22px">'
                    + "".join(f'<li style="margin:3px 0;font-size:14px;line-height:1.6;color:#334155">{b}</li>'
                              for b in bullets) + "</ul>")
                bullets.clear()

        while i < n:
            ln = lines[i]
            if _is_table_row(ln) and i + 1 < n and _is_sep(lines[i + 1]):
                flush_bullets()
                blk = [ln]
                i += 1
                while i < n and (_is_table_row(lines[i]) or _is_sep(lines[i])):
                    blk.append(lines[i]); i += 1
                out.append(_table_html(blk))
                continue
            h = _HEADING.match(ln)
            if h:
                flush_bullets()
                lvl = len(h.group(1))
                size = {1: 21, 2: 17, 3: 15}.get(lvl, 14)
                out.append(f'<div style="font-weight:700;font-size:{size}px;color:#0f172a;'
                           f'margin:16px 0 6px">{_inline(h.group(2).strip())}</div>')
                i += 1
                continue
            b = _BULLET.match(ln)
            if b:
                bullets.append(_inline(b.group(2).strip()))
                i += 1
                continue
            if _HR.match(ln):
                flush_bullets()
                out.append('<hr style="border:none;border-top:1px solid #e2e8f0;margin:14px 0">')
                i += 1
                continue
            if not ln.strip():
                flush_bullets()
                i += 1
                continue
            flush_bullets()
            out.append(f'<p style="margin:8px 0;font-size:14px;line-height:1.65;color:#334155">'
                       f'{_inline(ln.strip())}</p>')
            i += 1
        flush_bullets()

        heading = (f'<div style="font-size:22px;font-weight:800;color:#0f172a;margin-bottom:4px">'
                   f'{_html.escape(title)}</div>'
                   f'<div style="height:3px;width:48px;background:#4f46e5;border-radius:2px;margin-bottom:14px"></div>'
                   if title else "")
        return (
            '<div style="font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;'
            'max-width:680px;margin:0 auto;padding:22px;color:#1f2937;background:#ffffff">'
            f"{heading}{''.join(out)}"
            '<div style="margin-top:20px;padding-top:12px;border-top:1px solid #eef2f7;'
            'font-size:11px;color:#94a3b8">Sent by your Advanced RAG assistant</div></div>')
    except Exception:
        return f"<pre style='white-space:pre-wrap;font-family:sans-serif'>{_html.escape(markdown_text or '')}</pre>"
