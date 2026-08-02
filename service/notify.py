"""Telegram notifications.

Telegram is optional. Without a bot token and chat id the message is logged and
the ticket is recorded as not notified, so the workflow still completes.
"""

from __future__ import annotations

import logging

import httpx

from service.config import get_settings

logger = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org"
TIMEOUT_SECONDS = 10.0
_MARKDOWN_V2_SPECIALS = r"_*[]()~`>#+-=|{}.!\\"


def escape(text: str) -> str:
    """Escape the characters Telegram reserves in MarkdownV2."""
    return "".join("\\" + char if char in _MARKDOWN_V2_SPECIALS else char for char in text)


def first_sentence(text: str, limit: int = 160) -> str:
    flat = " ".join(text.split())
    for end in (". ", "! ", "? "):
        head, separator, _ = flat.partition(end)
        if separator:
            flat = head + separator.strip()
            break
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def send(message: str) -> bool:
    """Post a message to the configured channel. Returns whether it was sent."""
    settings = get_settings()
    if not settings.telegram_enabled:
        logger.info("Telegram not configured, skipping notification: %s", message)
        return False

    url = f"{TELEGRAM_API}/bot{settings.telegram_bot_token}/sendMessage"
    payload = {
        "chat_id": settings.telegram_chat_id,
        "text": message,
        "parse_mode": "MarkdownV2",
        "disable_web_page_preview": True,
    }
    try:
        response = httpx.post(url, json=payload, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.warning("Telegram notification failed: %s", exc)
        return False
    return True
