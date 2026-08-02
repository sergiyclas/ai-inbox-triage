"""Reading one email and preparing the reply the owner could send.

Two calls, on purpose. The triage decision is a handful of short enum-shaped
fields, so it goes through a forced tool call with a strict schema and is never
parsed out of prose. The reply itself is prose, so it is asked for as prose:
a multi-paragraph letter squeezed into a JSON string field comes back mangled
often enough that it is not worth the round trip saved.

Whatever the model decides about replying is still overruled in code when the
headers already said the sender cannot be answered.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Any

import anthropic

from service.config import EMAIL_CATEGORIES, PROPOSED_ACTIONS, URGENCIES, get_settings
from service.mail.message import NEVER_REPLY

logger = logging.getLogger(__name__)

TRIAGE_MAX_TOKENS = 400
DRAFT_MAX_TOKENS = 900
HISTORY_LIMIT = 4
HISTORY_EXCERPT = 600

SYSTEM_PROMPT = """You triage the owner's email inbox.

Read the message and record exactly one decision through the analyze_email tool.

summary: one or two sentences in English saying what this is and what the sender
wants. No greeting, no filler, no restating the subject line.

category: client (a customer or someone you do business with), recruiter (job or
hiring outreach), invoice (bills, payments, receipts, anything about money),
notification (automated service or system message), newsletter (mass mailing),
personal (friends, family), spam, other.

needs_reply: true only when a person is genuinely expected to answer. Receipts,
delivery notices, newsletters and read-only notifications do not need a reply
even when they are worth reading.

urgency: now (someone is blocked or money is at risk), today, this_week, none.

proposed_action, one of:
  archive - no value in keeping it in the inbox.
  label_only - worth reading, but nothing needs to be sent back.
  reply - a reply should go out. Choose this whenever you can write a sensible
    one. Whether that reply needs the owner's approval before it is sent is
    decided afterwards by a separate policy, not by you, so do not withhold a
    reply in order to be careful. Money, contracts and anything sensitive are
    already handled there.
  escalate - even an acknowledgement would be wrong to send, because the message
    needs a decision only the owner can make before anything goes back. This is
    rare. A reply that acknowledges the request, states only what is already in
    the thread, and asks for whatever is missing is still a reply: prefer that
    over escalating. Not knowing an answer is a reason to ask for it, not a
    reason to stay silent.

confidence: how sure you are that this decision is right. Be honest. A message
you had to guess about belongs below 0.8.

reasoning: one sentence explaining the decision."""

DRAFT_SYSTEM_PROMPT = """You write email replies on the owner's behalf.

Output only the body of the reply. No subject line, no signature block, no
commentary about what you wrote - the service adds those and a person reads
your text before it goes anywhere.

Rules:
- Write in the same language as the incoming message.
- Match the sender's register: formal with a stranger, plain with a colleague.
- Answer the actual question and stop. Do not pad with pleasantries.
- Never invent facts, prices, dates, availability or commitments. When the
  answer depends on something you were not told, ask for it instead of
  guessing, or say plainly that the owner will confirm."""

ANALYZE_TOOL = {
    "name": "analyze_email",
    "description": "Record the triage decision for one incoming email.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "summary": {
                "type": "string",
                "description": "One or two sentences in English: what this is and what it wants.",
            },
            "category": {"type": "string", "enum": list(EMAIL_CATEGORIES)},
            "needs_reply": {
                "type": "boolean",
                "description": "Whether a person is expected to answer this message.",
            },
            "urgency": {"type": "string", "enum": list(URGENCIES)},
            "proposed_action": {"type": "string", "enum": list(PROPOSED_ACTIONS)},
            "confidence": {
                "type": "number",
                "description": "Probability between 0 and 1 that this decision is right.",
            },
            "reasoning": {
                "type": "string",
                "description": "One sentence explaining the decision.",
            },
        },
        "required": [
            "summary",
            "category",
            "needs_reply",
            "urgency",
            "proposed_action",
            "confidence",
            "reasoning",
        ],
        "additionalProperties": False,
    },
}


class AnalysisError(RuntimeError):
    """The model could not be reached or answered in an unusable shape."""


@dataclass(frozen=True)
class Analysis:
    summary: str
    category: str
    needs_reply: bool
    urgency: str
    proposed_action: str
    draft_reply: str
    confidence: float
    reasoning: str


@lru_cache
def get_client() -> anthropic.Anthropic:
    settings = get_settings()
    if not settings.anthropic_api_key:
        raise AnalysisError("ANTHROPIC_API_KEY is not set")
    return anthropic.Anthropic(api_key=settings.anthropic_api_key)


def build_prompt(email: dict[str, Any], history: list[dict[str, Any]] | None = None) -> str:
    lines = []
    if history:
        lines.append("Earlier in this thread, oldest first:")
        for entry in history[-HISTORY_LIMIT:]:
            lines.append(f"- {entry.get('sender', 'unknown')}: {_excerpt(entry.get('body'))}")
            if entry.get("final_reply"):
                lines.append(f"  we replied: {_excerpt(entry['final_reply'])}")
        lines.append("")

    if email.get("prefilter") in NEVER_REPLY:
        lines.append(
            "This sender cannot receive replies. Summarise it, but do not draft one."
        )
        lines.append("")

    lines.append(f"From: {email.get('sender_name') or ''} <{email.get('sender', '')}>")
    lines.append(f"To: {email.get('recipients', '')}")
    lines.append(f"Date: {email.get('received_at', '')}")
    lines.append(f"Subject: {email.get('subject', '')}")
    lines.append("")
    lines.append(email.get("body") or "(empty message)")
    return "\n".join(lines)


def _excerpt(text: str | None, limit: int = HISTORY_EXCERPT) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def analyze(email: dict[str, Any], history: list[dict[str, Any]] | None = None) -> Analysis:
    """Triage the message and, when a reply is due, write one."""
    prompt = build_prompt(email, history)
    triage = enforce_reply_ban(_triage(prompt), email.get("prefilter"))
    if triage.proposed_action != "reply":
        return triage

    draft = _draft(prompt).strip()
    if not draft:
        # A reply nobody wrote is not a reply; hand it to a person instead.
        return replace(triage, proposed_action="escalate", needs_reply=True)
    return replace(triage, draft_reply=draft)


def _triage(prompt: str) -> Analysis:
    settings = get_settings()
    try:
        message = get_client().messages.create(
            model=settings.anthropic_model,
            max_tokens=TRIAGE_MAX_TOKENS,
            system=SYSTEM_PROMPT,
            tools=[ANALYZE_TOOL],
            tool_choice={"type": "tool", "name": "analyze_email"},
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.APIError as exc:
        raise AnalysisError(f"Anthropic API error: {exc}") from exc
    return parse_response(message)


def _draft(prompt: str) -> str:
    settings = get_settings()
    try:
        message = get_client().messages.create(
            model=settings.anthropic_model,
            max_tokens=DRAFT_MAX_TOKENS,
            system=DRAFT_SYSTEM_PROMPT,
            messages=[
                {"role": "user", "content": f"{prompt}\n\nWrite the reply."}
            ],
        )
    except anthropic.APIError as exc:
        raise AnalysisError(f"Anthropic API error while drafting: {exc}") from exc
    return extract_text(message)


def extract_text(message: object) -> str:
    parts = [
        block.text
        for block in getattr(message, "content", None) or []
        if getattr(block, "type", None) == "text"
    ]
    return "\n".join(parts).strip()


def parse_response(message: object) -> Analysis:
    """Pull the tool call out of a Messages API response."""
    for block in getattr(message, "content", None) or []:
        if getattr(block, "type", None) != "tool_use":
            continue
        if getattr(block, "name", None) != ANALYZE_TOOL["name"]:
            continue
        payload = getattr(block, "input", None)
        if not isinstance(payload, dict):
            break
        return _build(payload)
    raise AnalysisError("model response contained no analyze_email tool call")


def _build(payload: dict) -> Analysis:
    try:
        category = str(payload["category"])
        urgency = str(payload["urgency"])
        proposed_action = str(payload["proposed_action"])
        confidence = float(payload["confidence"])
        summary = str(payload["summary"]).strip()
        reasoning = str(payload["reasoning"]).strip()
        needs_reply = bool(payload["needs_reply"])
    except (KeyError, TypeError, ValueError) as exc:
        raise AnalysisError(f"incomplete analysis: {payload!r}") from exc

    if category not in EMAIL_CATEGORIES:
        raise AnalysisError(f"unknown category: {category!r}")
    if urgency not in URGENCIES:
        raise AnalysisError(f"unknown urgency: {urgency!r}")
    if proposed_action not in PROPOSED_ACTIONS:
        raise AnalysisError(f"unknown action: {proposed_action!r}")

    return Analysis(
        summary=summary,
        category=category,
        needs_reply=needs_reply,
        urgency=urgency,
        proposed_action=proposed_action,
        draft_reply="",
        confidence=min(max(confidence, 0.0), 1.0),
        reasoning=reasoning,
    )


def enforce_reply_ban(analysis: Analysis, prefilter: str | None) -> Analysis:
    """The headers have the last word on whether a reply may exist at all."""
    if prefilter not in NEVER_REPLY:
        return analysis
    if not (analysis.needs_reply or analysis.draft_reply or analysis.proposed_action == "reply"):
        return analysis

    logger.info("Dropping a reply for a %s sender", prefilter)
    return replace(
        analysis,
        needs_reply=False,
        draft_reply="",
        proposed_action=(
            "label_only" if analysis.proposed_action == "reply" else analysis.proposed_action
        ),
    )
