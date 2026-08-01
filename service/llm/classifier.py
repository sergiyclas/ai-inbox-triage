"""Ticket classification through the Anthropic Messages API.

The model is forced to answer through a single tool call with a strict schema,
so the service never parses free-form text.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache

import anthropic

from service.config import CATEGORIES, PRIORITIES, get_settings

logger = logging.getLogger(__name__)

MAX_TOKENS = 300

SYSTEM_PROMPT = (
    "You triage incoming customer support tickets. "
    "Read the ticket and record exactly one classification through the "
    "classify_ticket tool.\n"
    "Categories: billing (charges, invoices, subscriptions), technical (bugs, "
    "outages, how-to), refund (money back, cancellations with a refund ask), "
    "spam (marketing, phishing, nonsense), other (anything else).\n"
    "Priority: high when the customer is blocked, charged incorrectly, or "
    "reports a security or data-loss problem; medium for normal problems; "
    "low for questions and cosmetic issues.\n"
    "Confidence is your own probability that the category is correct. "
    "Be honest: a vague ticket that could belong to several categories must "
    "score below 0.8 so a human reviews it. Reasoning is one short sentence."
)

CLASSIFY_TOOL = {
    "name": "classify_ticket",
    "description": "Record the triage classification for one support ticket.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "category": {
                "type": "string",
                "enum": list(CATEGORIES),
                "description": "Best matching category for the ticket.",
            },
            "priority": {
                "type": "string",
                "enum": list(PRIORITIES),
                "description": "How urgently a human needs to act on the ticket.",
            },
            "confidence": {
                "type": "number",
                "description": "Probability between 0 and 1 that the category is correct.",
            },
            "reasoning": {
                "type": "string",
                "description": "One sentence explaining the classification.",
            },
        },
        "required": ["category", "priority", "confidence", "reasoning"],
        "additionalProperties": False,
    },
}


class ClassificationError(RuntimeError):
    """The model could not be reached or answered in an unusable shape."""


@dataclass(frozen=True)
class Classification:
    category: str
    priority: str
    confidence: float
    reasoning: str


@lru_cache
def get_client() -> anthropic.Anthropic:
    settings = get_settings()
    if not settings.anthropic_api_key:
        raise ClassificationError("ANTHROPIC_API_KEY is not set")
    return anthropic.Anthropic(api_key=settings.anthropic_api_key)


def classify(subject: str, body: str) -> Classification:
    settings = get_settings()
    try:
        message = get_client().messages.create(
            model=settings.anthropic_model,
            max_tokens=MAX_TOKENS,
            system=SYSTEM_PROMPT,
            tools=[CLASSIFY_TOOL],
            tool_choice={"type": "tool", "name": "classify_ticket"},
            messages=[
                {"role": "user", "content": f"Subject: {subject}\n\nBody: {body}"}
            ],
        )
    except anthropic.APIError as exc:
        raise ClassificationError(f"Anthropic API error: {exc}") from exc

    return parse_response(message)


def parse_response(message: object) -> Classification:
    """Pull the tool call out of a Messages API response."""
    blocks = getattr(message, "content", None) or []
    for block in blocks:
        if getattr(block, "type", None) != "tool_use":
            continue
        if getattr(block, "name", None) != CLASSIFY_TOOL["name"]:
            continue
        payload = getattr(block, "input", None)
        if not isinstance(payload, dict):
            break
        return _build(payload)
    raise ClassificationError("model response contained no classify_ticket tool call")


def _build(payload: dict) -> Classification:
    try:
        category = str(payload["category"])
        priority = str(payload["priority"])
        confidence = float(payload["confidence"])
        reasoning = str(payload["reasoning"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ClassificationError(f"incomplete classification: {payload!r}") from exc

    if category not in CATEGORIES:
        raise ClassificationError(f"unknown category: {category!r}")
    if priority not in PRIORITIES:
        raise ClassificationError(f"unknown priority: {priority!r}")

    return Classification(
        category=category,
        priority=priority,
        confidence=min(max(confidence, 0.0), 1.0),
        reasoning=reasoning.strip(),
    )
