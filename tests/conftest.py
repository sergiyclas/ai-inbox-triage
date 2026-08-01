from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from service.config import get_settings
from service.storage import db


@pytest.fixture(autouse=True)
def environment(tmp_path, monkeypatch):
    """Isolate every test from the developer's .env and database file."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001")
    monkeypatch.setenv("CONFIDENCE_THRESHOLD", "0.8")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "tickets.db"))
    get_settings.cache_clear()
    db.init_db()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client():
    from service.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client
