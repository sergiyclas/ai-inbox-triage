from __future__ import annotations

import itertools

import pytest
from fastapi.testclient import TestClient

from service.config import get_settings
from service.storage import db, emails


@pytest.fixture(autouse=True)
def environment(tmp_path, monkeypatch):
    """Isolate every test from the developer's .env and database file."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001")
    monkeypatch.setenv("CONFIDENCE_THRESHOLD", "0.8")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "triage.db"))
    monkeypatch.setenv("IMAP_HOST", "mail.test")
    monkeypatch.setenv("IMAP_PORT", "3143")
    monkeypatch.setenv("IMAP_USER", "me@example.com")
    monkeypatch.setenv("IMAP_PASSWORD", "secret")
    monkeypatch.setenv("IMAP_SSL", "false")
    monkeypatch.setenv("IMAP_FOLDER", "INBOX")
    monkeypatch.setenv("MAILBOX_ADDRESS", "me@example.com")
    get_settings.cache_clear()
    db.init_db()
    emails.init_db()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client():
    from service.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def seed_email():
    """Put one plain message in the mailbox log and return its id."""
    from service.mail.message import InboundEmail

    counter = itertools.count(1)

    def factory(**overrides):
        index = next(counter)
        defaults = {
            "message_id": f"<seed{index}@client.example>",
            "thread_key": f"<seed{index}@client.example>",
            "sender": "oksana@client.example",
            "sender_name": "Oksana Palenko",
            "recipients": "me@example.com",
            "subject": "March invoice",
            "body": "Could you send the invoice for March?",
            "received_at": "2026-03-03T07:15:00+00:00",
            "prefilter": None,
        }
        email_id = emails.insert(InboundEmail(**{**defaults, **overrides}))
        assert email_id is not None
        return email_id

    return factory
