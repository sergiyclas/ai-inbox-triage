"""Telegram: the digest, its buttons, and the taps that come back.

The digest is not a read-only notification. Each waiting message carries the
decisions worth making from a phone, and tapping one resumes the same paused
n8n run the web queue would have resumed.

Telegram stays optional. Without a token every call here is a logged no-op and
the rest of the service carries on.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from service.config import get_settings

logger = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org"
TIMEOUT_SECONDS = 15.0
_MARKDOWN_V2_SPECIALS = r"_*[]()~`>#+-=|{}.!\\"

Keyboard = list[list[dict[str, Any]]]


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


def _call(
    method: str, payload: dict[str, Any], *, timeout: float = TIMEOUT_SECONDS
) -> dict[str, Any] | None:
    settings = get_settings()
    if not settings.telegram_enabled:
        logger.info("Telegram not configured, skipping %s", method)
        return None
    try:
        response = httpx.post(
            f"{TELEGRAM_API}/bot{settings.telegram_bot_token}/{method}",
            json=payload,
            timeout=timeout,
        )
        response.raise_for_status()
        body = response.json()
    except httpx.HTTPError as exc:
        logger.warning("Telegram %s failed: %s", method, exc)
        return None

    # Telegram answers 200 with ok=false for logical failures, so the status
    # code alone is not enough to call this a success.
    if not body.get("ok"):
        logger.warning("Telegram %s refused: %s", method, body.get("description"))
        return None
    return body


def send(message: str, keyboard: Keyboard | None = None) -> bool:
    """Post a message to the configured channel. Returns whether it was sent."""
    settings = get_settings()
    if not settings.telegram_enabled:
        logger.info("Telegram not configured, skipping notification: %s", message)
        return False

    payload: dict[str, Any] = {
        "chat_id": settings.telegram_chat_id,
        "text": message,
        "parse_mode": "MarkdownV2",
        "disable_web_page_preview": True,
    }
    if keyboard:
        payload["reply_markup"] = {"inline_keyboard": keyboard}
    return _call("sendMessage", payload) is not None


def acknowledge(callback_id: str, text: str) -> None:
    """Clear the spinner on the tapped button and show a short toast."""
    _call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:200]})


def replace_keyboard(message_id: int, keyboard: Keyboard) -> None:
    """Rewrite the buttons under a message that was already sent."""
    _call(
        "editMessageReplyMarkup",
        {
            "chat_id": get_settings().telegram_chat_id,
            "message_id": message_id,
            "reply_markup": {"inline_keyboard": keyboard},
        },
    )


def edit_message(message_id: int, text: str, keyboard: Keyboard | None = None) -> bool:
    """Rewrite a message in place, so an outcome replaces the thing it decided."""
    payload: dict[str, Any] = {
        "chat_id": get_settings().telegram_chat_id,
        "message_id": message_id,
        "text": text,
        "parse_mode": "MarkdownV2",
        "disable_web_page_preview": True,
        "reply_markup": {"inline_keyboard": keyboard or []},
    }
    return _call("editMessageText", payload) is not None


def set_commands(commands: list[dict[str, str]]) -> None:
    """Publish the command list so clients can offer it. Best effort."""
    _call("setMyCommands", {"commands": commands})


def get_updates(offset: int, limit: int = 50, wait: int = 0) -> list[dict[str, Any]]:
    """Read taps since the given update id.

    With `wait` above zero this is a long poll: Telegram holds the connection
    until something happens, so a tap comes back in milliseconds instead of
    waiting for the next tick of a schedule.
    """
    body = _call(
        "getUpdates",
        {
            "offset": offset,
            "limit": limit,
            "timeout": wait,
            "allowed_updates": ["callback_query", "channel_post", "message"],
        },
        timeout=TIMEOUT_SECONDS + wait,
    )
    if not body or not body.get("ok"):
        return []
    return body.get("result", [])
