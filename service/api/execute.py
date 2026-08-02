"""Carrying out the decision: file it, draft the reply, or send it."""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from service import policy
from service.config import get_settings
from service.mail import outbox
from service.mail.imap import MailboxError
from service.storage import emails

logger = logging.getLogger(__name__)
router = APIRouter()

#: Filed, nothing left to do.
ACTION_FILED = "filed"
#: Moved out of the inbox.
ACTION_ARCHIVED = "archived"
#: A reply is waiting in the Drafts folder for the owner to send.
ACTION_DRAFTED = "drafted"
#: The reply went out.
ACTION_SENT = "sent"
#: A person has to deal with this one.
ACTION_ESCALATED = "escalated"


class ExecuteRequest(BaseModel):
    resolved_by: Literal["ai", "human"] = "ai"
    reply: str | None = None
    action: str | None = None


class ExecuteResponse(BaseModel):
    email_id: int
    final_action: str
    resolved_by: str
    reply_sent: bool
    note: str


@router.post("/emails/{email_id}/execute", response_model=ExecuteResponse)
def execute(email_id: int, request: ExecuteRequest) -> ExecuteResponse:
    """Do the thing the triage decided on.

    Called twice in the workflow: straight away for messages the policy cleared,
    and again after a person has approved or edited the draft.
    """
    email = emails.get(email_id)
    if email is None:
        raise HTTPException(status_code=404, detail="unknown email")

    action = request.action or email.get("proposed_action") or "label_only"
    reply = (request.reply if request.reply is not None else email.get("draft_reply")) or ""
    approved_by_person = request.resolved_by == "human"

    try:
        final_action, note = _carry_out(email, action, reply, approved_by_person)
    except MailboxError as exc:
        logger.error("Could not carry out %s for email %s: %s", action, email_id, exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    emails.finish(
        email_id,
        final_action=final_action,
        final_reply=reply if final_action in (ACTION_SENT, ACTION_DRAFTED) else "",
        resolved_by=request.resolved_by,
    )
    logger.info("Email %s finished as %s (%s)", email_id, final_action, note)
    return ExecuteResponse(
        email_id=email_id,
        final_action=final_action,
        resolved_by=request.resolved_by,
        reply_sent=final_action == ACTION_SENT,
        note=note,
    )


def _carry_out(
    email: dict, action: str, reply: str, approved_by_person: bool
) -> tuple[str, str]:
    if action == "archive":
        moved = outbox.archive(email)
        return (
            (ACTION_ARCHIVED, "moved out of the inbox")
            if moved
            else (ACTION_FILED, "archiving is switched off, logged only")
        )

    if action in ("label_only", "escalate") or not reply:
        if action == "escalate":
            return ACTION_ESCALATED, "left for the owner to handle"
        return ACTION_FILED, "nothing to send"

    if _may_send(approved_by_person):
        outbox.send(email, reply)
        return ACTION_SENT, "reply sent"

    outbox.save_draft(email, reply)
    return ACTION_DRAFTED, "reply waiting in Drafts"


def _may_send(approved_by_person: bool) -> bool:
    """The kill switch stops the service, not the owner.

    With `auto_send_enabled` off nothing goes out on the service's own initiative;
    replies land in Drafts instead. A person who reads a draft and presses send
    is the authority here, so their reply still goes out - as long as SMTP is
    configured at all.
    """
    if not get_settings().smtp_enabled:
        return False
    if approved_by_person:
        return True
    return bool(policy.load()["auto_send_enabled"])
