"""Typed tool graph (Phase 2) — binds plan steps to CONCRETE tools.

The workspace agent used to pick tools freeform from a flat catalog, which is exactly where
a weak model drops "as a PDF" and reaches for ``send_message``. This module makes the
mapping deterministic: a ``Delivery`` becomes ordered, typed ``PlanStep``s, each bound to an
exact ``provider.action`` plus its required params — so the planner NAMES the tool instead
of guessing, and the steps chain in a fixed order.

Action names mirror the live MCP catalog (``app/integrations/providers/*/tools.py``) —
keep them in sync. Pure module: no LLM, no I/O.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app.orchestration.plan import Channel, Delivery, PlanStep


@dataclass(frozen=True)
class ToolSpec:
    """A delivery-capable tool: its exact name, when to use it, and its required params."""
    name: str
    purpose: str
    required: tuple[str, ...] = ()

    def signature(self) -> str:
        return f"{self.name}({', '.join(self.required)})"


# Only the DELIVERY-capable tools — the ones the plan must bind precisely. Gathering tools
# (web/db/rag) stay freeform; the model picks those fine, and the loop guards them.
DELIVERY_TOOLS: dict[str, ToolSpec] = {
    "slack.upload_pdf": ToolSpec(
        "slack.upload_pdf",
        "deliver a PDF to a Slack channel (renders REAL charts from your markdown tables)",
        ("channel", "content", "filename"),
    ),
    "slack.send_message": ToolSpec(
        "slack.send_message", "post a markdown message to ONE Slack channel", ("channel", "text"),
    ),
    "slack.broadcast_message": ToolSpec(
        "slack.broadcast_message", "post the same message to EVERY Slack channel", ("text",),
    ),
    "slack.upload_file": ToolSpec(
        "slack.upload_file", "upload raw text content as a file to Slack",
        ("channels", "content", "filename"),
    ),
    "slack.send_drive_file": ToolSpec(
        "slack.send_drive_file", "send an EXISTING Google Drive file to Slack",
        ("channel", "drive_file_name"),
    ),
    "gmail.send_email": ToolSpec(
        "gmail.send_email", "send an email", ("to", "subject", "body"),
    ),
    "drive.upload_pdf": ToolSpec(
        "drive.upload_pdf",
        "render a polished PDF (real charts from your markdown tables) and SAVE it to Google Drive",
        ("content", "filename"),
    ),
    "drive.upload_file": ToolSpec(
        "drive.upload_file", "save raw text content as a new file to Google Drive",
        ("content", "filename"),
    ),
}


def tool_for_delivery(d: Delivery) -> list[ToolSpec]:
    """The exact tool(s) that satisfy this delivery — deterministic, no guessing.

    Charts route to ``upload_pdf`` on purpose: Slack cannot render a chart inline, so the
    only way to actually deliver one is inside a file.
    """
    out: list[ToolSpec] = []
    if Channel.SLACK in d.channels:
        if d.wants_pdf or d.wants_charts:
            out.append(DELIVERY_TOOLS["slack.upload_pdf"])
        elif d.broadcast:
            out.append(DELIVERY_TOOLS["slack.broadcast_message"])
        else:
            out.append(DELIVERY_TOOLS["slack.send_message"])
    if Channel.EMAIL in d.channels:
        out.append(DELIVERY_TOOLS["gmail.send_email"])
    if Channel.DRIVE in d.channels:
        # A PDF/charts save renders a document; otherwise save the raw text as a file.
        out.append(DELIVERY_TOOLS["drive.upload_pdf" if (d.wants_pdf or d.wants_charts) else "drive.upload_file"])
    return out


def steps_for(d: Delivery, goal: str = "", reuse: bool = False) -> list[PlanStep]:
    """Delivery constraints → ordered, tool-bound steps (each depends on the previous)."""
    steps: list[PlanStep] = []

    def add(action: str, tool: Optional[str] = None) -> None:
        deps = [steps[-1].id] if steps else []
        steps.append(PlanStep(id=f"s{len(steps) + 1}", action=action, tool=tool, depends_on=deps))

    if reuse:
        add("Reuse the answer already in this conversation as the content — do NOT re-gather it.")
    else:
        g = (goal or "").strip()
        add(f"Gather the data needed for: {g[:90]}" if g else "Gather the data needed.")
    if d.wants_charts:
        add("Put the key numbers into a Markdown table (the PDF renders charts from it).")
    for spec in tool_for_delivery(d):
        tgt = f" to #{d.slack_channel}" if (d.slack_channel and spec.name.startswith("slack.")) else ""
        add(f"Deliver{tgt} — {spec.purpose}", tool=spec.signature())
    return steps


def render_steps(steps: list[PlanStep]) -> str:
    """Render steps as a numbered, tool-bound checklist for the controller prompt."""
    if not steps:
        return ""
    out = ["STEPS (do them in this order):"]
    for i, s in enumerate(steps, 1):
        call = f"  →  call {s.tool}" if s.tool else ""
        out.append(f"  {i}. {s.action}{call}")
    return "\n".join(out)
