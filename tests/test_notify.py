from __future__ import annotations

import httpx

from service import notify
from service.config import get_settings


def build(**overrides):
    values = {
        "ticket_id": 7,
        "subject": "Charged twice (order #1204)",
        "body": "My card shows two charges. Please refund one of them.",
        "category": "billing",
        "priority": "high",
        "resolved_by": "ai",
    }
    values.update(overrides)
    return notify.build_message(**values)


def test_message_escapes_markdown_v2_specials():
    message = build()

    assert "\\#1204" in message
    assert "\\(order" in message
    assert message.startswith("*Ticket \\#7*")


def test_message_shows_who_decided():
    assert "resolved by: *AI*" in build(resolved_by="ai")
    assert "resolved by: *human*" in build(resolved_by="human")


def test_message_quotes_only_the_first_sentence():
    message = build(body="First sentence. Second sentence that should be dropped.")

    assert "First sentence" in message
    assert "Second sentence" not in message


def test_long_single_sentence_is_truncated():
    assert len(notify.first_sentence("word " * 200)) <= 160


def test_send_is_a_no_op_without_configuration(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("Telegram must not be called when unconfigured")

    monkeypatch.setattr(notify.httpx, "post", fail)

    assert notify.send("anything") is False


def test_send_posts_to_the_configured_channel(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "-1001234567890")
    get_settings.cache_clear()
    sent = {}

    class Response:
        def raise_for_status(self):
            return None

    def fake_post(url, json=None, timeout=None):
        sent["url"] = url
        sent["json"] = json
        return Response()

    monkeypatch.setattr(notify.httpx, "post", fake_post)

    assert notify.send("hello") is True
    assert sent["url"] == "https://api.telegram.org/bot123:abc/sendMessage"
    assert sent["json"]["chat_id"] == "-1001234567890"
    assert sent["json"]["parse_mode"] == "MarkdownV2"


def test_transport_failure_does_not_break_the_workflow(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "-100")
    get_settings.cache_clear()

    def fake_post(url, json=None, timeout=None):
        raise httpx.ConnectTimeout("timed out")

    monkeypatch.setattr(notify.httpx, "post", fake_post)

    assert notify.send("hello") is False


def test_the_bot_token_is_not_written_to_logs():
    """httpx logs the request URL, and the token is part of the Telegram URL."""
    import logging

    from service.main import create_app

    create_app()

    assert logging.getLogger("httpx").level >= logging.WARNING
