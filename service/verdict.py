"""Applying a reviewer's verdict, wherever it came from.

The web queue and the Telegram buttons are two front ends for the same thing:
record what the person chose and resume the n8n run that has been paused since
the message arrived.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from service.storage import emails

logger = logging.getLogger(__name__)

RESUME_TIMEOUT_SECONDS = 10.0

VERDICTS = ("send", "draft", "skip")
_ACTIONS = {"send": "reply", "draft": "reply", "skip": "label_only"}


class VerdictError(RuntimeError):
    """The verdict could not be applied."""

    def __init__(self, message: str, *, status: int) -> None:
        super().__init__(message)
        self.status = status


def apply(email_id: int, verdict: str, reply: str | None = None) -> dict[str, Any]:
    """Record the verdict and let the paused workflow continue."""
    if verdict not in VERDICTS:
        raise VerdictError(f"unknown verdict {verdict!r}", status=422)

    email = emails.get(email_id)
    if email is None:
        raise VerdictError("unknown email", status=404)
    if email["status"] != emails.STATUS_PENDING:
        raise VerdictError("this email is not awaiting review", status=409)

    payload = {
        "email_id": email_id,
        "action": _ACTIONS[verdict],
        "reply": "" if verdict == "skip" else (reply or email["draft_reply"] or ""),
        # Only a deliberate "send" carries the reviewer's authority to put mail
        # on the wire; "draft" asks for it to be parked in the Drafts folder.
        "resolved_by": "human" if verdict == "send" else "ai",
    }

    try:
        response = httpx.post(
            email["resume_url"], json=payload, timeout=RESUME_TIMEOUT_SECONDS
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.error("Could not resume the run for email %s: %s", email_id, exc)
        raise VerdictError(f"could not resume the workflow: {exc}", status=502) from exc

    return {**payload, "verdict": verdict, "status": "resumed"}
