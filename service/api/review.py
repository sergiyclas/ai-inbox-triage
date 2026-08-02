"""The human half: what is waiting, and what the reviewer decided about it."""

from __future__ import annotations

import logging
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from service import digest, policy
from service.config import get_settings
from service.storage import emails

logger = logging.getLogger(__name__)
router = APIRouter()

RESUME_TIMEOUT_SECONDS = 10.0


class ApprovalRequest(BaseModel):
    resume_url: str = Field(min_length=1)


class ReviewDecision(BaseModel):
    verdict: Literal["send", "draft", "skip"]
    reply: str | None = None


@router.post("/emails/{email_id}/approvals")
def park_for_review(email_id: int, request: ApprovalRequest) -> dict:
    """Hold the email until a person decides, remembering how to resume the run."""
    if not emails.mark_awaiting(email_id, request.resume_url):
        raise HTTPException(status_code=404, detail="unknown email")
    return {"email_id": email_id, "status": "pending"}


@router.get("/api/approvals")
def waiting_for_review() -> dict:
    return {"pending": emails.list_by_status(emails.STATUS_PENDING)}


@router.post("/api/approvals/{email_id}")
def record_decision(email_id: int, request: ReviewDecision) -> dict:
    """Take the reviewer's verdict and let the paused workflow continue."""
    email = emails.get(email_id)
    if email is None:
        raise HTTPException(status_code=404, detail="unknown email")
    if email["status"] != emails.STATUS_PENDING:
        raise HTTPException(status_code=409, detail="this email is not awaiting review")

    action = {"send": "reply", "draft": "reply", "skip": "label_only"}[request.verdict]
    reply = "" if request.verdict == "skip" else (request.reply or email["draft_reply"] or "")
    payload = {
        "email_id": email_id,
        "action": action,
        "reply": reply,
        # Only a deliberate "send" carries the reviewer's authority to put mail
        # on the wire; "draft" asks for it to be parked in the Drafts folder.
        "resolved_by": "human" if request.verdict == "send" else "ai",
    }

    try:
        response = httpx.post(
            email["resume_url"], json=payload, timeout=RESUME_TIMEOUT_SECONDS
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.error("Could not resume the run for email %s: %s", email_id, exc)
        raise HTTPException(
            status_code=502, detail=f"could not resume the workflow: {exc}"
        ) from exc

    return {**payload, "verdict": request.verdict, "status": "resumed"}


class DigestRequest(BaseModel):
    review_url: str | None = None
    skip_when_empty: bool = True


@router.post("/digest")
def send_digest(request: DigestRequest) -> dict:
    """One summary of everything since the last one, on the schedule n8n owns."""
    review_url = request.review_url or get_settings().public_url + "/review"
    return digest.send(review_url, skip_when_empty=request.skip_when_empty)


@router.get("/api/digest/preview")
def preview_digest() -> dict:
    collected = digest.collect()
    return {
        "arrived": collected["arrived"],
        "waiting": len(collected["waiting"]),
        "handled": collected["handled"],
        "message": digest.render(collected, get_settings().public_url + "/review"),
    }


@router.get("/api/overview")
def overview() -> dict:
    return {
        "summary": emails.overview(),
        "policy": policy.describe(),
        "recent": emails.list_recent(),
    }


@router.get("/health")
def health() -> dict:
    settings = get_settings()
    return {
        "status": "ok",
        "model": settings.anthropic_model,
        "anthropic_configured": bool(settings.anthropic_api_key),
        "mailbox_configured": settings.mailbox_enabled,
        "smtp_configured": settings.smtp_enabled,
        "telegram_configured": settings.telegram_enabled,
        "auto_send_enabled": policy.load()["auto_send_enabled"],
        "archive_enabled": settings.archive_enabled,
    }
