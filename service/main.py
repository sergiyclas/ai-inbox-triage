"""FastAPI application for the triage service."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from service.api import execute, mailbox, pages, routes
from service.config import STATIC_DIR
from service.storage import db, emails

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
# httpx logs the full request URL, and the Telegram bot token is part of that URL.
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    db.init_db()
    emails.init_db()
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="AI Inbox Triage",
        description="Human-in-the-loop ticket triage service driven by an n8n workflow.",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.include_router(routes.router)
    app.include_router(mailbox.router)
    app.include_router(execute.router)
    app.include_router(pages.router)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


app = create_app()
