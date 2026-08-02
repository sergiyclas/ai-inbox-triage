"""Mailbox endpoints. The n8n scheduler drives the poll; the browser reads the log."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from service.config import EmailCategory, ProposedAction, Urgency, get_settings
from service.llm.analyzer import AnalysisError, analyze
from service.mail import imap
from service.mail.message import InboundEmail
from service.policy import decide
from service.storage import emails

logger = logging.getLogger(__name__)
router = APIRouter()


def one_hour_ago() -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")


class PolledEmail(BaseModel):
    id: int
    subject: str
    sender: str
    prefilter: str | None
    needs_analysis: bool


class PollResponse(BaseModel):
    folder: str
    fetched: int
    new: int
    skipped: int
    emails: list[PolledEmail]


def store(email: InboundEmail, uid: int | None = None) -> int | None:
    """Persist one message, returning its row id or None when already stored."""
    return emails.insert(email, uid)


@router.post("/emails/poll", response_model=PollResponse)
def poll_mailbox() -> PollResponse:
    """Fetch everything above the read watermark and store what is new.

    Flags in the mailbox are never touched, so polling a real inbox does not
    mark anything as read.
    """
    settings = get_settings()
    if not settings.mailbox_enabled:
        raise HTTPException(status_code=503, detail="mailbox is not configured")

    folder = settings.imap_folder
    last_uid = emails.get_last_uid(folder)
    try:
        fetched = imap.fetch_new(last_uid)
    except imap.MailboxError as exc:
        logger.error("Mailbox poll failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    stored: list[PolledEmail] = []
    skipped = 0
    for uid, email in fetched:
        email_id = store(email, uid)
        if email_id is None:
            continue
        if not email.needs_analysis:
            skipped += 1
            continue
        stored.append(
            PolledEmail(
                id=email_id,
                subject=email.subject,
                sender=email.sender,
                prefilter=email.prefilter,
                needs_analysis=True,
            )
        )

    if fetched:
        emails.set_last_uid(folder, max(uid for uid, _ in fetched))

    logger.info(
        "Polled %s: %d fetched, %d to analyse, %d skipped by headers",
        folder,
        len(fetched),
        len(stored),
        skipped,
    )
    return PollResponse(
        folder=folder,
        fetched=len(fetched),
        new=len(stored),
        skipped=skipped,
        emails=stored,
    )


class AnalysisResponse(BaseModel):
    email_id: int
    summary: str
    category: EmailCategory
    needs_reply: bool
    urgency: Urgency
    proposed_action: ProposedAction
    draft_reply: str
    confidence: float
    reasoning: str
    decision: str
    decision_reason: str


@router.post("/emails/{email_id}/analyze", response_model=AnalysisResponse)
def analyze_email(email_id: int) -> AnalysisResponse:
    """Summarise the message and, when a reply is due, draft it."""
    email = emails.get(email_id)
    if email is None:
        raise HTTPException(status_code=404, detail="unknown email")

    history = emails.thread_history(email["thread_key"], email_id)
    try:
        analysis = analyze(email, history)
    except AnalysisError as exc:
        logger.error("Analysis failed for email %s: %s", email_id, exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    emails.save_analysis(
        email_id,
        summary=analysis.summary,
        category=analysis.category,
        needs_reply=analysis.needs_reply,
        urgency=analysis.urgency,
        proposed_action=analysis.proposed_action,
        draft_reply=analysis.draft_reply,
        confidence=analysis.confidence,
        reasoning=analysis.reasoning,
    )

    decision = decide(
        {**email, **vars(analysis)},
        auto_sends_last_hour=emails.auto_sends_since(one_hour_ago()),
    )
    emails.save_decision(email_id, decision.decision, decision.reason)
    logger.info(
        "Email %s: %s -> %s (%s)",
        email_id,
        analysis.proposed_action,
        decision.decision,
        decision.reason,
    )
    return AnalysisResponse(
        email_id=email_id,
        decision=decision.decision,
        decision_reason=decision.reason,
        **vars(analysis),
    )


@router.get("/api/emails")
def recent_emails(limit: int = 30) -> dict:
    return {"emails": emails.list_recent(limit)}


@router.get("/api/emails/{email_id}")
def one_email(email_id: int) -> dict:
    email = emails.get(email_id)
    if email is None:
        raise HTTPException(status_code=404, detail="unknown email")
    return email
