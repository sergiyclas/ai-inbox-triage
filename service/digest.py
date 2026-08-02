"""The one message a day the owner actually reads.

The per-message loop is deliberately silent. Everything worth knowing is
collected here and sent on a schedule, so a busy mailbox costs one
notification rather than one per email.
"""

from __future__ import annotations

import logging
from typing import Any

from service import notify
from service.storage import emails

logger = logging.getLogger(__name__)

MAX_LISTED = 8
SUMMARY_LIMIT = 110


def collect() -> dict[str, Any]:
    """Everything that has happened since the last digest went out."""
    fresh = emails.since_last_digest()
    waiting = emails.list_by_status(emails.STATUS_PENDING)

    handled: dict[str, int] = {}
    for email in fresh:
        if email.get("final_action"):
            handled[email["final_action"]] = handled.get(email["final_action"], 0) + 1
        elif email.get("status") == emails.STATUS_SKIPPED:
            handled["filed from headers"] = handled.get("filed from headers", 0) + 1

    return {
        "arrived": len(fresh),
        "waiting": waiting,
        "handled": handled,
        "needs_reply": [
            email
            for email in fresh
            if email.get("needs_reply") and email.get("status") != emails.STATUS_PENDING
        ],
        "email_ids": [email["id"] for email in fresh],
    }


def _line(email: dict[str, Any]) -> str:
    who = email.get("sender_name") or email.get("sender") or "unknown"
    summary = email.get("summary") or email.get("subject") or ""
    if len(summary) > SUMMARY_LIMIT:
        summary = summary[: SUMMARY_LIMIT - 1].rstrip() + "…"
    return f"• *{notify.escape(who)}* — {notify.escape(summary)}"


def render(collected: dict[str, Any], review_url: str) -> str:
    """A MarkdownV2 digest for Telegram."""
    waiting = collected["waiting"]
    lines = [f"📥 *{collected['arrived']} new* in the mailbox"]

    if collected["handled"]:
        parts = ", ".join(
            f"{count} {notify.escape(name)}" for name, count in sorted(collected["handled"].items())
        )
        lines.append(f"Handled without you: {parts}")

    if waiting:
        lines.append("")
        lines.append(f"*{len(waiting)} waiting for you:*")
        for email in waiting[:MAX_LISTED]:
            lines.append(_line(email))
        if len(waiting) > MAX_LISTED:
            lines.append(notify.escape(f"…and {len(waiting) - MAX_LISTED} more"))
        lines.append("")
        lines.append(f"[Open the review queue]({review_url})")
    else:
        lines.append("")
        lines.append("Nothing needs you right now\\.")

    return "\n".join(lines)


def send(review_url: str, *, skip_when_empty: bool = True) -> dict[str, Any]:
    """Build and send the digest. Returns what it contained."""
    collected = collect()
    if skip_when_empty and not collected["arrived"] and not collected["waiting"]:
        logger.info("Nothing to report, skipping the digest")
        return {"sent": False, "reason": "nothing to report", **_counts(collected)}

    message = render(collected, review_url)
    sent = notify.send(message)
    if collected["email_ids"]:
        emails.mark_digested(collected["email_ids"])
    return {"sent": sent, "reason": "" if sent else "telegram not configured", **_counts(collected)}


def _counts(collected: dict[str, Any]) -> dict[str, Any]:
    return {
        "arrived": collected["arrived"],
        "waiting": len(collected["waiting"]),
        "handled": collected["handled"],
    }
