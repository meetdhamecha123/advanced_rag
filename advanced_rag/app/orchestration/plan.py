"""
Orchestration plan — the typed spine shared by the workspace agent's planner,
executor, and verifier (Phase 0). Pure module: no LLM, no I/O, no side effects.

A ``Plan`` captures WHAT the agent must accomplish and — critically — the DELIVERY
constraints (send as PDF, with charts, to a Slack channel, by email) that the
improvise-only loop kept dropping. ``extract_delivery()`` detects those constraints
*deterministically* from the prompt so they can never be silently forgotten;
Phase 1's LLM planner fills in the ordered steps on top of this.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class Channel(str, Enum):
    SLACK = "slack"
    EMAIL = "email"
    DRIVE = "drive"
    DOCS = "docs"
    SHEETS = "sheets"
    INLINE = "inline"   # just answer in the chat, nowhere external


class Format(str, Enum):
    PDF = "pdf"
    CHART = "chart"     # the user wants visual charts, not just a table
    TABLE = "table"
    CSV = "csv"
    TEXT = "text"


@dataclass
class Delivery:
    """Where + how the result must be delivered — the constraints the agent MUST honor."""
    channels: list[Channel] = field(default_factory=list)
    formats: list[Format] = field(default_factory=list)
    slack_channel: Optional[str] = None      # "#social" → "social"
    recipients: list[str] = field(default_factory=list)   # explicit email addresses
    broadcast: bool = False                  # "all Slack channels"

    @property
    def wants_pdf(self) -> bool:
        return Format.PDF in self.formats

    @property
    def wants_charts(self) -> bool:
        return Format.CHART in self.formats

    @property
    def is_share(self) -> bool:
        """True when the result must leave the chat (Slack/email/Drive/etc.)."""
        return any(c is not Channel.INLINE for c in self.channels)

    def summary(self) -> str:
        parts: list[str] = []
        if self.formats:
            parts.append("+".join(f.value for f in self.formats))
        if self.slack_channel:
            parts.append(f"slack #{self.slack_channel}")
        elif Channel.SLACK in self.channels:
            parts.append("slack" + (" (all channels)" if self.broadcast else ""))
        if self.recipients:
            parts.append("email → " + ", ".join(self.recipients))
        elif Channel.EMAIL in self.channels:
            parts.append("email")
        for c in (Channel.DRIVE, Channel.DOCS, Channel.SHEETS):
            if c in self.channels:
                parts.append(c.value)
        return " · ".join(parts) or "inline answer"


@dataclass
class PlanStep:
    """One ordered step in a plan. The freeform ``action`` is filled by the Phase 1
    LLM planner; ``tool`` is resolved to a concrete provider.action in Phase 2."""
    id: str
    action: str
    tool: Optional[str] = None
    depends_on: list[str] = field(default_factory=list)
    done: bool = False


@dataclass
class Plan:
    goal: str
    delivery: Delivery
    steps: list[PlanStep] = field(default_factory=list)
    reuse_prior: bool = False   # "send it / that / this" → reuse the existing answer


# ── Deterministic constraint extraction ──────────────────────────────────────────

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_SLACK_CH_RE = re.compile(r"#\s*([a-z0-9][a-z0-9._\-]{0,79})", re.I)
# "send/share/post/email … it/that/this/the result/report/news/data" → reuse prior work
_REUSE_RE = re.compile(
    r"\b(send|share|export|post|email|forward|deliver|give)\b[^.?!]{0,48}"
    r"\b(it|that|this|the\s+(result|report|answer|news|data|above|same|dashboard|table|file))\b",
    re.I,
)
_PDF_RE = re.compile(r"\bpdf\b|\b(as|in|to)\s+(a\s+)?(document|report)\b|document\s+format|report\s+file", re.I)
_CHART_RE = re.compile(r"\bchart|\bgraph|\bplot|\bvisuali|\bdiagram\b", re.I)
_CSV_RE = re.compile(r"\bcsv\b|\bspreadsheet\b|\bexcel\b", re.I)
_TABLE_RE = re.compile(r"\btable\b|\btabular\b", re.I)
_BROADCAST_RE = re.compile(r"\ball\b[^.?!]{0,24}\bchannels?\b|\bevery\s+channel\b|\bbroadcast\b", re.I)
# A real delivery INTENT — a verb that moves the result somewhere, or "create/make a
# <document>". Mentioning a format/app as the SUBJECT of a question ("how many pdf files")
# is NOT intent.
_DELIVERY_VERB = re.compile(
    r"\b(send|share|post|e-?mail|mail|upload|deliver|forward|broadcast|attach|dm|drop)\b", re.I)
_CREATE_DOC = re.compile(
    r"\b(create|make|generate|build|produce|prepare|write)\b[^.?!]{0,28}"
    r"\b(pdf|document|report|doc|slides?|spreadsheet|file)\b", re.I)
# Google-workspace TARGETS ("... to Google Drive / Docs / Sheets"). A "save/upload to Drive"
# phrase counts as delivery intent even though "save" isn't a generic delivery verb — but a
# plain question that merely mentions Drive as a SOURCE ("... in my drive") must NOT (no target verb).
_DRIVE_TARGET = re.compile(
    r"\b(upload|save|put|export|send|store|add)\b[^.?!]{0,24}\b(google\s+)?drive\b"
    r"|\b(to|into|onto)\s+(google\s+)?drive\b", re.I)
_DOCS_TARGET = re.compile(
    r"\b(to|into|as)\s+(a\s+)?(google\s+)?docs?\b|\bcreate\b[^.?!]{0,20}\bdocs?\b", re.I)
_SHEETS_TARGET = re.compile(
    r"\b(to|into|as)\s+(a\s+)?(google\s+)?sheets?\b|\bcreate\b[^.?!]{0,20}\bsheets?\b", re.I)


def _delivery_intent(p: str, low: str) -> bool:
    return bool(
        _DELIVERY_VERB.search(low)
        or _CREATE_DOC.search(low)
        or _DRIVE_TARGET.search(low)     # "save/upload ... to Google Drive"
        or _DOCS_TARGET.search(low)
        or _SHEETS_TARGET.search(low)
        or _SLACK_CH_RE.search(p)        # an explicit #channel
        or _EMAIL_RE.search(p)           # an explicit email address
    )


def extract_delivery(prompt: str) -> Delivery:
    """Detect delivery channels + formats from the user's words — deterministic, so the
    "as a PDF", "with charts", "#social" constraints can never be silently dropped.

    Conservative both ways: it must NOT fire on a plain question that merely MENTIONS pdf /
    excel / drive ("how many pdf files are in Drive?") — that isn't a delivery request. So
    detection is GATED behind an actual delivery INTENT (a send/upload verb, a "create a
    document" phrase, an explicit #channel, or an email address). No intent → inline answer."""
    p = prompt or ""
    low = p.lower()
    d = Delivery()

    if not _delivery_intent(p, low):
        d.channels.append(Channel.INLINE)
        return d

    # ── formats ──
    if _PDF_RE.search(low):
        d.formats.append(Format.PDF)
    if _CHART_RE.search(low):
        d.formats.append(Format.CHART)
    if _CSV_RE.search(low):
        d.formats.append(Format.CSV)
    if _TABLE_RE.search(low) and Format.PDF not in d.formats:
        d.formats.append(Format.TABLE)

    # ── channels ──
    slack_m = _SLACK_CH_RE.search(p)
    if slack_m or re.search(r"\bslack\b", low):
        d.channels.append(Channel.SLACK)
        if slack_m:
            d.slack_channel = slack_m.group(1).lower()
        if _BROADCAST_RE.search(low):
            d.broadcast = True

    emails = _EMAIL_RE.findall(p)
    if emails or re.search(r"\b(e-?mail|gmail)\b", low):
        d.channels.append(Channel.EMAIL)
        d.recipients = emails

    # Drive/Docs/Sheets only as a TARGET ("upload/save/... to drive"), never as a data
    # SOURCE ("... in google drive", "from my drive").
    if _DRIVE_TARGET.search(low):
        d.channels.append(Channel.DRIVE)
    if _DOCS_TARGET.search(low):
        d.channels.append(Channel.DOCS)
    if _SHEETS_TARGET.search(low):
        d.channels.append(Channel.SHEETS)

    if not d.channels:
        d.channels.append(Channel.INLINE)
    return d


# A verb that PRODUCES the content in THIS prompt. When present, "send it" refers to what the
# same request asks us to gather/create now — NOT a prior answer. So it's a self-contained
# multi-step task ("give me the news AND send it as a PDF"), not a reuse-of-prior follow-up.
_GATHER_RE = re.compile(
    r"\b(give\s+me|get|find|fetch|search|look\s+up|latest|news|generate|create|make|build|"
    r"compile|gather|pull|prepare|draft|research|analy[sz]e|summar\w*|list|show|write|produce|"
    r"calculate|compute|download|retrieve)\b",
    re.I,
)


def wants_reuse(prompt: str) -> bool:
    """"send it / that / this to Slack" → reuse the EXISTING answer, don't re-gather.

    Returns False when the SAME prompt also contains a gather/produce verb ("give me the
    latest news and send it …"): there, "it" is the content being created this turn, so
    forcing reuse-of-prior would make the agent give up for lack of a previous answer."""
    p = prompt or ""
    if not _REUSE_RE.search(p):
        return False
    if _GATHER_RE.search(p):
        return False
    return True
