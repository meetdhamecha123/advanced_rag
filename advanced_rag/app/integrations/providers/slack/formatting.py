"""Markdown → Slack mrkdwn conversion.

The agent writes standard Markdown (``**bold**``, ``## headings``, ``[text](url)``,
``| tables |``). Slack's ``chat.postMessage`` renders *mrkdwn*, which is different:
``*bold*``, ``_italic_``, ``<url|text>``, and it has **no table support** — so a raw
Markdown answer shows literal ``**``/``##`` and mangled pipes, and worse, the model tends
to DROP table detail when it hand-formats for Slack.

This module converts a full Markdown answer to readable Slack mrkdwn WITHOUT losing data:
headings/bold/links are translated, and every table is rendered either as an aligned
monospace code block (narrow tables) or as one labelled record per row (wide tables) so
every cell survives.
"""
from __future__ import annotations

import re

_B = "•"  # bullet, escape-safe regardless of source-file encoding

_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*)$")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_BOLD_ALT = re.compile(r"__(.+?)__")
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_BULLET = re.compile(r"^(\s*)[-*+]\s+")
_HR = re.compile(r"^\s*([-*_])\1{2,}\s*$")


def _cell_text(s: str) -> str:
    """Strip Markdown emphasis/links from a table cell → plain text for alignment."""
    s = _BOLD.sub(r"\1", s)
    s = _BOLD_ALT.sub(r"\1", s)
    s = _LINK.sub(r"\1 (\2)", s)
    return re.sub(r"\s+", " ", s).strip()


def _inline(line: str) -> str:
    """Convert one non-table, non-code line of Markdown to Slack mrkdwn."""
    if _HR.match(line):
        return ""  # horizontal rule → blank (Slack has none)
    h = _HEADING.match(line)
    if h:
        line = f"*{h.group(2).strip()}*"          # heading → bold
    line = _BOLD.sub(r"*\1*", line)                # **bold** → *bold*
    line = _BOLD_ALT.sub(r"*\1*", line)            # __bold__ → *bold*
    line = _LINK.sub(r"<\2|\1>", line)             # [t](u)   → <u|t>
    line = _BULLET.sub(lambda m: f"{m.group(1)}{_B} ", line)  # -,*,+ → •
    return line


def _is_table_row(line: str) -> bool:
    s = line.strip()
    return s.startswith("|") and s.count("|") >= 2


def _is_sep_row(line: str) -> bool:
    s = line.strip()
    return bool(s) and set(s) <= set("|:- ") and "-" in s


def _split_row(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _table_to_slack(rows: list[str]) -> str:
    """Render a Markdown table (its raw lines) to Slack — aligned block or record list."""
    parsed: list[list[str]] = []
    for ln in rows:
        if _is_sep_row(ln):
            continue
        parsed.append([_cell_text(c) for c in _split_row(ln)])
    if not parsed:
        return ""
    ncol = max(len(r) for r in parsed)
    parsed = [r + [""] * (ncol - len(r)) for r in parsed]
    header, body = parsed[0], parsed[1:]
    # Drop a "template" data row that just repeats the header — some models emit one, which
    # produced the ugly "Funding round: Funding round" label==value duplication in Slack.
    body = [r for r in body if r != header]
    if not body:
        body = [header]  # header-only table → treat rows as data

    widths = [max(len(r[i]) for r in parsed) for i in range(ncol)]
    total = sum(widths) + 2 * (ncol - 1)

    # Narrow enough → aligned monospace code block (columns line up, scroll-free).
    if ncol <= 4 and total <= 68 and all(w <= 22 for w in widths):
        out = ["  ".join(header[i].ljust(widths[i]) for i in range(ncol)).rstrip(),
               "  ".join("-" * widths[i] for i in range(ncol))]
        for r in body:
            out.append("  ".join(r[i].ljust(widths[i]) for i in range(ncol)).rstrip())
        return "```\n" + "\n".join(out) + "\n```"

    # Wide → one labelled record per row: bold first column, then "field: value" bullets.
    blocks: list[str] = []
    for r in body:
        lead = r[0] or (header[0] if header[0] else _B)
        lines = [f"*{lead}*"]
        for i in range(1, ncol):
            if r[i]:
                label = header[i] if header[i] else f"col{i + 1}"
                lines.append(f"   {_B} {label}: {r[i]}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def chunk_message(text: str, limit: int = 3600) -> list[str]:
    """Split a long message into ≤limit-char pieces on line boundaries, so a big answer is
    delivered IN FULL across several Slack messages instead of being truncated."""
    text = (text or "").strip()
    if len(text) <= limit:
        return [text] if text else []
    out: list[str] = []
    cur: list[str] = []
    size = 0
    for line in text.split("\n"):
        while len(line) > limit:                       # hard-split an over-long single line
            if cur:
                out.append("\n".join(cur)); cur = []; size = 0
            out.append(line[:limit]); line = line[limit:]
        if size + len(line) + 1 > limit and cur:
            out.append("\n".join(cur)); cur = []; size = 0
        cur.append(line); size += len(line) + 1
    if cur:
        out.append("\n".join(cur))
    return out


def to_slack_mrkdwn(text: str) -> str:
    """Convert a full Markdown message to Slack mrkdwn, preserving tables + all data."""
    if not text or "|" not in text and "**" not in text and "#" not in text and "[" not in text:
        return text or ""
    lines = text.split("\n")
    out: list[str] = []
    i, n = 0, len(lines)
    in_code = False
    while i < n:
        ln = lines[i]
        if ln.lstrip().startswith("```"):        # keep fenced code verbatim
            in_code = not in_code
            out.append(ln)
            i += 1
            continue
        if in_code:
            out.append(ln)
            i += 1
            continue
        # A table = a header row immediately followed by a |---|---| separator.
        if _is_table_row(ln) and i + 1 < n and _is_sep_row(lines[i + 1]):
            block = [ln]
            i += 1
            while i < n and (_is_table_row(lines[i]) or _is_sep_row(lines[i])):
                block.append(lines[i])
                i += 1
            out.append(_table_to_slack(block))
            continue
        out.append(_inline(ln))
        i += 1
    # collapse 3+ blank lines to 2
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
