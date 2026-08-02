"""HTML pages: the review queue and the mailbox overview."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import FileResponse, RedirectResponse

from service.config import STATIC_DIR

router = APIRouter(include_in_schema=False)


@router.get("/")
def index() -> RedirectResponse:
    return RedirectResponse(url="/review")


@router.get("/review")
def review_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "review.html")


@router.get("/inbox")
def inbox_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "inbox.html")
