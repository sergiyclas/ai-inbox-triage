from __future__ import annotations

import httpx

from service import notify
from service.config import get_settings


def test_escaping_covers_the_markdown_v2_specials():
    assert notify.escape("Charged twice (order #1204)") == r"Charged twice \(order \#1204\)"


def test_only_the_first_sentence_is_quoted():
    text = notify.first_sentence("First sentence. Second sentence that should be dropped.")

    assert text == "First sentence."


def test_a_long_single_sentence_is_truncated():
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

        def json(self):
            return {"ok": True, "result": {"message_id": 1}}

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


def test_a_logical_refusal_is_not_treated_as_success(monkeypatch):
    """Telegram answers 200 with ok=false, so the status code is not enough."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "-100")
    get_settings.cache_clear()

    class Refused:
        def raise_for_status(self):
            return None

        def json(self):
            return {"ok": False, "description": "Bad Request: BUTTON_URL_INVALID"}

    monkeypatch.setattr(notify.httpx, "post", lambda url, json=None, timeout=None: Refused())

    assert notify.send("hello") is False
    assert notify.edit_message(1, "hello") is False
