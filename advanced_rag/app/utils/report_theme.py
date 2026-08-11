"""Adaptive visual identity for exported reports.

Every report used to render with one navy banner and one heading style, so a revenue
dashboard and a meeting summary arrived looking like the same document. This picks a
coherent design per report instead.

Two rules make that useful rather than random:

  1. **Stable.** The theme is derived from a hash of the report's title and opening
     content, so re-exporting the same report gives the same document. A reader who
     saw it yesterday recognises it today.
  2. **Coherent.** A theme is a complete set — cover treatment, heading treatment,
     table treatment, accent — not a random colour poured into a fixed template. The
     variation is structural, which is what actually stops it feeling like a form
     letter.

Content also steers the choice: a numbers-heavy report gets a data-forward theme, a
prose report gets an editorial one. So the design carries information rather than just
decorating.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

RGB = tuple[int, int, int]


@dataclass(frozen=True)
class ReportTheme:
    name: str
    # ── Palette ──────────────────────────────────────────────────────────────
    accent: RGB          # primary brand mark for this report
    deep: RGB            # darkest tone — covers, table headers
    tint: RGB            # pale wash for zebra rows and callouts
    ink: RGB             # body text
    muted: RGB           # secondary text
    rule: RGB            # hairlines

    # ── Structure (what actually makes reports look different) ───────────────
    cover: str           # band | split | rule | spine | boxed
    heading: str         # numbered | tab | rule | plain
    table_head: str      # rule | accent | caps   (never a filled block — see below)
    accent_bar: bool     # draw the spine down inner pages

    # ── Typography ───────────────────────────────────────────────────────────
    # A serif display face is what separates a *document* from a printout. Body copy
    # stays sans for screen legibility; only titles and section heads take the serif.
    display: str = "serif"   # serif | sans — face used for cover + headings

    @property
    def cover_is_dark(self) -> bool:
        """Cover treatments that paint a dark field and need light type on top."""
        return self.cover in ("band", "split", "boxed")


# Six complete identities. Each differs in STRUCTURE, not just hue — swapping only the
# accent would still read as the same document six times.
_THEMES: tuple[ReportTheme, ...] = (
    ReportTheme(
        name="midnight",
        accent=(14, 165, 233), deep=(15, 23, 42), tint=(241, 245, 249),
        ink=(30, 41, 59), muted=(100, 116, 139), rule=(226, 232, 240),
        cover="band", heading="numbered", table_head="rule", accent_bar=False,
        display="serif",
    ),
    ReportTheme(
        name="editorial",
        accent=(158, 26, 74), deep=(24, 24, 27), tint=(250, 246, 248),
        ink=(24, 24, 27), muted=(113, 113, 122), rule=(224, 224, 228),
        cover="rule", heading="rule", table_head="caps", accent_bar=False,
        display="serif",
    ),
    ReportTheme(
        name="forest",
        accent=(4, 120, 87), deep=(6, 51, 42), tint=(242, 251, 247),
        ink=(20, 45, 38), muted=(94, 122, 113), rule=(215, 232, 226),
        cover="split", heading="tab", table_head="accent", accent_bar=True,
        display="serif",
    ),
    ReportTheme(
        name="amber",
        accent=(180, 98, 6), deep=(69, 39, 10), tint=(253, 249, 241),
        ink=(60, 45, 25), muted=(140, 120, 95), rule=(236, 228, 214),
        cover="boxed", heading="numbered", table_head="rule", accent_bar=False,
        display="serif",
    ),
    ReportTheme(
        name="slate",
        accent=(67, 56, 202), deep=(30, 27, 75), tint=(246, 246, 253),
        ink=(35, 35, 60), muted=(110, 110, 140), rule=(226, 226, 240),
        cover="spine", heading="tab", table_head="caps", accent_bar=True,
        display="sans",
    ),
    ReportTheme(
        name="graphite",
        accent=(3, 105, 161), deep=(23, 23, 23), tint=(248, 248, 249),
        ink=(38, 38, 38), muted=(115, 115, 115), rule=(228, 228, 228),
        cover="minimal_rule", heading="plain", table_head="rule", accent_bar=False,
        display="sans",
    ),
)

# Themes that suit a numbers-heavy report vs a narrative one. Content type narrows the
# pool first; the hash then picks within it, so the choice is informed AND varied.
_DATA_THEMES = ("midnight", "slate", "forest", "graphite")
_PROSE_THEMES = ("editorial", "amber", "graphite")

_TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$", re.MULTILINE)
_NUMERIC = re.compile(r"[-+]?[\d,]+\.?\d*\s*[%$€₹]?")


def _is_data_heavy(markdown: str) -> bool:
    """Does this report lead with numbers, or with prose?

    Counted rather than guessed: markdown table rows plus the density of numeric
    tokens. A revenue board and a project update should not look alike.
    """
    md = markdown or ""
    table_rows = len(_TABLE_ROW.findall(md))
    if table_rows >= 6:
        return True
    words = max(len(md.split()), 1)
    return (len(_NUMERIC.findall(md)) / words) > 0.08


def pick_theme(title: str, markdown: str = "") -> ReportTheme:
    """Choose this report's identity — stable for identical input, varied across reports.

    md5 is used purely to spread the input evenly across the pool; nothing here is
    security-sensitive.
    """
    pool_names = _DATA_THEMES if _is_data_heavy(markdown) else _PROSE_THEMES
    pool = [t for t in _THEMES if t.name in pool_names] or list(_THEMES)

    # Hash title + the opening of the body: enough to separate two reports written on
    # the same day, stable enough that a re-export is identical.
    seed = f"{(title or '').strip().lower()}|{(markdown or '')[:400]}"
    digest = hashlib.md5(seed.encode("utf-8", "ignore")).hexdigest()
    return pool[int(digest[:8], 16) % len(pool)]


def theme_by_name(name: str) -> ReportTheme:
    """Explicit override, for callers that want a fixed identity."""
    for t in _THEMES:
        if t.name == name:
            return t
    return _THEMES[0]


__all__ = ["ReportTheme", "pick_theme", "theme_by_name"]
