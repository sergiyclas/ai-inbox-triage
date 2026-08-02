"""Getting mail out: threading headers, drafts, sending, archiving."""

from __future__ import annotations

import json

import pytest

from service import policy
from service.config import get_settings
from service.mail import outbox
from service.mail.imap import MailboxError

EMAIL = {
    "id": 1,
    "message_id": "<abc123@client.example>",
    "thread_key": "<root@client.example>",
    "sender": "oksana@client.example",
    "subject": "March invoice",
    "uid": 11,
}


@pytest.fixture(autouse=True)
def outgoing_allowed(tmp_path, monkeypatch):
    """SMTP configured and the kill switch off: the default posture."""
    monkeypatch.setenv("SMTP_HOST", "mail.test")
    monkeypatch.setenv("SMTP_PORT", "3025")
    monkeypatch.setenv("SMTP_STARTTLS", "false")
    monkeypatch.setenv("MAILBOX_ADDRESS", "me@example.com")
    path = tmp_path / "policy.json"
    path.write_text(
        json.dumps({"auto_send_enabled": False, "rules": [{"category": "*", "mode": "auto"}]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("POLICY_PATH", str(path))
    get_settings.cache_clear()
    policy.reload()
    yield
    policy.reload()


def allow_auto_send(tmp_path, monkeypatch):
    path = tmp_path / "policy-open.json"
    path.write_text(
        json.dumps({"auto_send_enabled": True, "rules": [{"category": "*", "mode": "auto"}]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("POLICY_PATH", str(path))
    get_settings.cache_clear()
    policy.reload()


def test_a_reply_threads_under_the_original_message():
    reply = outbox.build_reply(EMAIL, "Sending it today.")

    assert reply["To"] == "oksana@client.example"
    assert reply["Subject"] == "Re: March invoice"
    assert reply["In-Reply-To"] == "<abc123@client.example>"
    assert reply["References"] == "<root@client.example> <abc123@client.example>"
    assert "Sending it today." in reply.get_content()


def test_a_subject_that_is_already_a_reply_is_not_prefixed_twice():
    reply = outbox.build_reply({**EMAIL, "subject": "Re: March invoice"}, "ok")

    assert reply["Subject"] == "Re: March invoice"


def test_the_signature_is_appended_when_configured(monkeypatch):
    monkeypatch.setenv("MAIL_SIGNATURE", "-- \nSerhiy")
    get_settings.cache_clear()

    assert "Serhiy" in outbox.build_reply(EMAIL, "ok").get_content()


def test_sending_without_smtp_is_refused(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "")
    get_settings.cache_clear()

    with pytest.raises(MailboxError, match="SMTP is not configured"):
        outbox.send(EMAIL, "ok")


def test_archiving_is_a_no_op_until_it_is_switched_on(monkeypatch):
    def fail():
        raise AssertionError("the mailbox must not be touched")

    monkeypatch.setattr(outbox, "connect", fail)

    assert outbox.archive(EMAIL) is False


def test_a_message_without_a_uid_is_not_archived(monkeypatch):
    monkeypatch.setenv("ARCHIVE_ENABLED", "true")
    get_settings.cache_clear()

    def fail():
        raise AssertionError("the mailbox must not be touched")

    monkeypatch.setattr(outbox, "connect", fail)

    assert outbox.archive({**EMAIL, "uid": None}) is False


@pytest.fixture
def transport(monkeypatch):
    """Record what the service tried to do with the mailbox."""
    calls = {"sent": [], "drafted": [], "archived": []}
    monkeypatch.setattr(
        "service.api.execute.outbox.send",
        lambda email, body: calls["sent"].append(body),
    )
    monkeypatch.setattr(
        "service.api.execute.outbox.save_draft",
        lambda email, body: calls["drafted"].append(body),
    )
    monkeypatch.setattr(
        "service.api.execute.outbox.archive",
        lambda email: bool(calls["archived"].append(email["id"])) or True,
    )
    return calls


def test_with_the_kill_switch_on_a_reply_becomes_a_draft(client, seed_email, transport):
    email_id = seed_email()
    client.post(f"/emails/{email_id}/execute", json={"resolved_by": "ai", "action": "reply", "reply": "Hello"})

    assert transport["drafted"] == ["Hello"]
    assert transport["sent"] == []


def test_the_kill_switch_does_not_stop_a_person(client, seed_email, transport):
    """A reviewer who reads the draft and presses send is the authority."""
    email_id = seed_email()

    payload = client.post(
        f"/emails/{email_id}/execute",
        json={"resolved_by": "human", "action": "reply", "reply": "Hello"},
    ).json()

    assert transport["sent"] == ["Hello"]
    assert payload["final_action"] == "sent"
    assert payload["reply_sent"] is True


def test_the_service_sends_on_its_own_once_allowed(
    client, seed_email, transport, tmp_path, monkeypatch
):
    allow_auto_send(tmp_path, monkeypatch)
    email_id = seed_email()

    payload = client.post(
        f"/emails/{email_id}/execute",
        json={"resolved_by": "ai", "action": "reply", "reply": "Hello"},
    ).json()

    assert transport["sent"] == ["Hello"]
    assert payload["final_action"] == "sent"


def test_an_edited_reply_replaces_the_draft(client, seed_email, transport, tmp_path, monkeypatch):
    allow_auto_send(tmp_path, monkeypatch)
    email_id = seed_email()

    client.post(
        f"/emails/{email_id}/execute",
        json={"resolved_by": "human", "action": "reply", "reply": "Rewritten by a person"},
    )

    assert transport["sent"] == ["Rewritten by a person"]
    assert client.get(f"/api/emails/{email_id}").json()["final_reply"] == "Rewritten by a person"


def test_archiving_is_recorded(client, seed_email, transport):
    email_id = seed_email()

    payload = client.post(
        f"/emails/{email_id}/execute", json={"resolved_by": "ai", "action": "archive"}
    ).json()

    assert payload["final_action"] == "archived"
    assert transport["archived"] == [email_id]


def test_a_message_with_nothing_to_send_is_just_filed(client, seed_email, transport):
    email_id = seed_email()

    payload = client.post(
        f"/emails/{email_id}/execute", json={"resolved_by": "ai", "action": "label_only"}
    ).json()

    assert payload["final_action"] == "filed"
    assert transport["sent"] == []
    assert transport["drafted"] == []


def test_an_escalation_is_left_for_the_owner(client, seed_email, transport):
    email_id = seed_email()

    payload = client.post(
        f"/emails/{email_id}/execute", json={"resolved_by": "human", "action": "escalate"}
    ).json()

    assert payload["final_action"] == "escalated"


def test_a_transport_failure_is_reported_and_the_email_stays_open(
    client, seed_email, monkeypatch
):
    email_id = seed_email()

    def explode(email, body):
        raise MailboxError("could not save the draft: NO [TRYCREATE]")

    monkeypatch.setattr("service.api.execute.outbox.save_draft", explode)

    response = client.post(
        f"/emails/{email_id}/execute",
        json={"resolved_by": "ai", "action": "reply", "reply": "Hello"},
    )

    assert response.status_code == 502
    assert client.get(f"/api/emails/{email_id}").json()["status"] != "done"


def test_executing_an_unknown_email_is_a_404(client):
    assert client.post("/emails/999/execute", json={}).status_code == 404


class FakeImap:
    """An IMAP server with no Drafts folder, like a fresh mailbox."""

    def __init__(self):
        self.created = []
        self.appended = 0

    def append(self, folder, flags, when, raw):
        self.appended += 1
        if folder not in self.created:
            return "NO", [b"[TRYCREATE] APPEND failed. No such folder : Drafts"]
        return "OK", [b"APPEND completed"]

    def create(self, folder):
        self.created.append(folder)
        return "OK", [b"CREATE completed"]

    def subscribe(self, folder):
        return "OK", [b"SUBSCRIBE completed"]


def test_a_missing_drafts_folder_is_created_and_the_draft_retried(monkeypatch):
    """[TRYCREATE] is IMAP for 'make the folder and try again'."""
    from contextlib import contextmanager

    server = FakeImap()

    @contextmanager
    def fake_connect():
        yield server

    monkeypatch.setattr(outbox, "connect", fake_connect)

    outbox.save_draft(EMAIL, "Sending it today.")

    assert server.created == ["Drafts"]
    assert server.appended == 2


def test_a_draft_that_keeps_failing_is_reported(monkeypatch):
    from contextlib import contextmanager

    class Stubborn(FakeImap):
        def create(self, folder):
            return "NO", [b"CREATE failed"]

    @contextmanager
    def fake_connect():
        yield Stubborn()

    monkeypatch.setattr(outbox, "connect", fake_connect)

    with pytest.raises(MailboxError, match="could not save the draft"):
        outbox.save_draft(EMAIL, "Sending it today.")
