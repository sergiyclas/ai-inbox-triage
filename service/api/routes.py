"""JSON endpoints. The n8n workflow drives the first three; the browser uses the rest."""

from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from service import notify
from service.config import Category, Priority, ResolvedBy, get_settings
from service.llm.classifier import ClassificationError, classify
from service.storage import db

logger = logging.getLogger(__name__)
router = APIRouter()

RESUME_TIMEOUT_SECONDS = 10.0


class ClassifyRequest(BaseModel):
    subject: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=20_000)


class ClassifyResponse(BaseModel):
    ticket_id: int
    category: Category
    priority: Priority
    confidence: float
    reasoning: str
    threshold: float
    needs_review: bool


class ApprovalRequest(BaseModel):
    ticket_id: int
    resume_url: str = Field(min_length=1)


class ResolveRequest(BaseModel):
    ticket_id: int
    category: Category
    priority: Priority
    resolved_by: ResolvedBy


class DecisionRequest(BaseModel):
    category: Category
    priority: Priority


@router.post("/classify", response_model=ClassifyResponse)
def classify_ticket(request: ClassifyRequest) -> ClassifyResponse:
    """Classify a ticket, store it, and tell the caller which branch to take."""
    try:
        result = classify(request.subject, request.body)
    except ClassificationError as exc:
        logger.error("Classification failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    ticket_id = db.insert_ticket(
        subject=request.subject,
        body=request.body,
        category=result.category,
        priority=result.priority,
        confidence=result.confidence,
        reasoning=result.reasoning,
    )
    threshold = get_settings().confidence_threshold
    return ClassifyResponse(
        ticket_id=ticket_id,
        category=result.category,
        priority=result.priority,
        confidence=result.confidence,
        reasoning=result.reasoning,
        threshold=threshold,
        needs_review=result.confidence < threshold,
    )


@router.post("/approvals")
def register_approval(request: ApprovalRequest) -> dict:
    """Park a ticket for human review and remember how to resume the workflow."""
    if not db.mark_pending(request.ticket_id, request.resume_url):
        raise HTTPException(status_code=404, detail="unknown ticket")
    return {"ticket_id": request.ticket_id, "status": "pending"}


@router.post("/resolve")
def resolve_ticket(request: ResolveRequest) -> dict:
    """Write the final decision, notify Telegram and close the ticket."""
    ticket = db.get_ticket(request.ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="unknown ticket")

    notified = notify.send(
        notify.build_message(
            ticket_id=request.ticket_id,
            subject=ticket["subject"],
            body=ticket["body"],
            category=request.category,
            priority=request.priority,
            resolved_by=request.resolved_by,
        )
    )
    db.resolve_ticket(
        request.ticket_id,
        category=request.category,
        priority=request.priority,
        resolved_by=request.resolved_by,
        notified=notified,
    )
    return {
        "ticket_id": request.ticket_id,
        "status": "resolved",
        "category": request.category,
        "priority": request.priority,
        "resolved_by": request.resolved_by,
        "notified": notified,
    }


@router.get("/health")
def health() -> dict:
    settings = get_settings()
    return {
        "status": "ok",
        "model": settings.anthropic_model,
        "anthropic_configured": bool(settings.anthropic_api_key),
        "telegram_configured": settings.telegram_enabled,
        "confidence_threshold": settings.confidence_threshold,
    }


@router.get("/api/approvals")
def pending_approvals() -> dict:
    return {"pending": db.list_pending()}


@router.post("/api/approvals/{ticket_id}")
def submit_decision(ticket_id: int, request: DecisionRequest) -> dict:
    """Record the reviewer's choice and resume the paused n8n execution."""
    ticket = db.get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="unknown ticket")
    if ticket["status"] != "pending":
        raise HTTPException(status_code=409, detail="ticket is not awaiting review")

    db.record_human_decision(ticket_id, request.category, request.priority)
    payload = {
        "ticket_id": ticket_id,
        "category": request.category,
        "priority": request.priority,
        "resolved_by": "human",
    }
    try:
        response = httpx.post(
            ticket["resume_url"], json=payload, timeout=RESUME_TIMEOUT_SECONDS
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.error("Could not resume execution for ticket %s: %s", ticket_id, exc)
        raise HTTPException(
            status_code=502, detail=f"could not resume the workflow: {exc}"
        ) from exc

    return {**payload, "status": "resumed"}


@router.get("/api/stats")
def stats() -> dict:
    return {"summary": db.stats(), "recent": db.list_recent()}
