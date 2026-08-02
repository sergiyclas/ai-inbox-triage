"""FastAPI application for the triage service."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from service import telegram_buttons
from service.api import execute, mailbox, pages, review
from service.config import STATIC_DIR
from service.storage import emails, state

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
# httpx logs the full request URL, and the Telegram bot token is part of that URL.
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    emails.init_db()
    state.init_db()
    telegram_buttons.register_commands()
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="AI Inbox Triage",
        description="Reads a mailbox, drafts the replies, and asks a person about the ones that matter.",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.include_router(review.router)
    app.include_router(mailbox.router)
    app.include_router(execute.router)
    app.include_router(pages.router)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


app = create_app()
