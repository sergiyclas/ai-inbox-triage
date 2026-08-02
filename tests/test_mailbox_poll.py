"""Polling the mailbox: what gets stored, what gets skipped, what the watermark does."""

from __future__ import annotations

from email.message import EmailMessage

import pytest

from service.config import get_settings
from service.mail import imap
from service.mail.message import parse
from service.storage import emails


def raw(subject: str, message_id: str, sender="oksana@client.example", headers=None) -> bytes:
    email = EmailMessage()
    email["From"] = sender
    email["To"] = "me@example.com"
    email["Subject"] = subject
    email["Message-ID"] = message_id
    email["Date"] = "Tue, 3 Mar 2026 09:15:00 +0200"
    for name, value in (headers or {}).items():
        email[name] = value
    email.set_content("Body of " + subject)
    return email.as_bytes()


@pytest.fixture
def mailbox(monkeypatch):
    """A fake IMAP server: a list of (uid, raw message) the poller reads from."""
    box: list[tuple[int, bytes]] = []

    def fake_fetch(last_uid, limit=50):
        return [
            (uid, parse(body, get_settings().mailbox_address))
            for uid, body in box
            if uid > last_uid
        ][:limit]

    monkeypatch.setattr(imap, "fetch_new", fake_fetch)
    monkeypatch.setattr("service.api.mailbox.imap.fetch_new", fake_fetch)
    return box


def test_new_messages_are_stored_and_returned_for_analysis(client, mailbox):
    mailbox.append((11, raw("March invoice", "<a@client.example>")))
    mailbox.append((12, raw("Quick question", "<b@client.example>")))

    payload = client.post("/emails/poll").json()

    assert payload["fetched"] == 2
    assert payload["new"] == 2
    assert payload["skipped"] == 0
    assert [item["subject"] for item in payload["emails"]] == [
        "March invoice",
        "Quick question",
    ]


def test_polling_twice_does_not_return_the_same_message_again(client, mailbox):
    mailbox.append((11, raw("March invoice", "<a@client.example>")))
    client.post("/emails/poll")

    second = client.post("/emails/poll").json()

    assert second["fetched"] == 0
    assert second["new"] == 0
    assert emails.get_last_uid("INBOX") == 11


def test_a_resent_message_id_is_not_stored_twice(client, mailbox):
    mailbox.append((11, raw("March invoice", "<same@client.example>")))
    client.post("/emails/poll")
    emails.set_last_uid("INBOX", 0)
    mailbox.append((12, raw("March invoice", "<same@client.example>")))

    payload = client.post("/emails/poll").json()

    assert payload["fetched"] == 2
    assert payload["new"] == 0
    assert len(client.get("/api/emails").json()["emails"]) == 1


def test_bulk_mail_is_counted_but_never_queued_for_the_model(client, mailbox):
    mailbox.append(
        (11, raw("Weekly digest", "<n@news.example>", headers={"List-Unsubscribe": "<u>"}))
    )
    mailbox.append((12, raw("March invoice", "<a@client.example>")))

    payload = client.post("/emails/poll").json()

    assert payload["fetched"] == 2
    assert payload["new"] == 1
    assert payload["skipped"] == 1
    assert emails.counts_by_status() == {"ingested": 1, "skipped": 1}


def test_our_own_message_never_reaches_the_queue(client, mailbox):
    mailbox.append((11, raw("Note to self", "<s@example.com>", sender="me@example.com")))

    payload = client.post("/emails/poll").json()

    assert payload["new"] == 0
    assert payload["skipped"] == 1


def test_the_watermark_advances_even_when_everything_was_skipped(client, mailbox):
    mailbox.append(
        (30, raw("Newsletter", "<n@news.example>", headers={"Precedence": "bulk"}))
    )

    client.post("/emails/poll")

    assert emails.get_last_uid("INBOX") == 30


def test_an_unreachable_mailbox_is_reported_as_502(client, monkeypatch):
    def explode(last_uid, limit=50):
        raise imap.MailboxError("cannot reach mail.test: connection refused")

    monkeypatch.setattr("service.api.mailbox.imap.fetch_new", explode)

    response = client.post("/emails/poll")

    assert response.status_code == 502
    assert "connection refused" in response.json()["detail"]


def test_polling_without_configuration_is_503(client, monkeypatch):
    monkeypatch.setenv("IMAP_HOST", "")
    get_settings.cache_clear()

    assert client.post("/emails/poll").status_code == 503


def test_a_stored_message_can_be_read_back(client, mailbox):
    mailbox.append((11, raw("March invoice", "<a@client.example>")))
    email_id = client.post("/emails/poll").json()["emails"][0]["id"]

    stored = client.get(f"/api/emails/{email_id}").json()

    assert stored["sender"] == "oksana@client.example"
    assert stored["status"] == "ingested"
    assert stored["uid"] == 11


def test_unknown_email_is_a_404(client):
    assert client.get("/api/emails/999").status_code == 404
