"""HTML pages: the approval queue and the statistics dashboard."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import FileResponse, RedirectResponse

from service.config import STATIC_DIR

router = APIRouter(include_in_schema=False)


@router.get("/")
def index() -> RedirectResponse:
    return RedirectResponse(url="/approvals")


@router.get("/approvals")
def approvals_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "approvals.html")


@router.get("/stats")
def stats_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "stats.html")
