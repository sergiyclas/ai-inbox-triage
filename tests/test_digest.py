"""One message on a schedule, instead of one per email."""

from __future__ import annotations

import pytest

from service import digest
from service.storage import emails

REVIEW_URL = "http://localhost:8501/review"


@pytest.fixture
def sent_messages(monkeypatch):
    messages = []
    monkeypatch.setattr(
        "service.digest.notify.send",
        lambda text, keyboard=None: bool(messages.append(text)) or True,
    )
    return messages


def analysed(email_id, **overrides):
    emails.save_analysis(
        email_id,
        summary=overrides.get("summary", "A client asks for the March invoice."),
        category=overrides.get("category", "client"),
        needs_reply=overrides.get("needs_reply", True),
        urgency="today",
        proposed_action=overrides.get("proposed_action", "reply"),
        draft_reply=overrides.get("draft_reply", "Sending it today."),
        confidence=0.9,
        reasoning="A direct request.",
    )
    return email_id


def parked(email_id):
    emails.save_decision(email_id, "approve", "client is always reviewed by a person")
    emails.mark_awaiting(email_id, "http://n8n:5678/webhook-waiting/1")
    return email_id


def test_the_digest_counts_what_arrived_and_what_waits(client, seed_email, sent_messages):
    parked(analysed(seed_email()))
    emails.finish(analysed(seed_email()), final_action="filed", final_reply="", resolved_by="ai")

    result = digest.send(REVIEW_URL)

    assert result["sent"] is True
    assert result["arrived"] == 2
    assert result["waiting"] == 1
    assert result["handled"] == {"filed": 1}


def test_the_message_lists_who_is_waiting_and_links_the_queue(client, seed_email, sent_messages):
    parked(analysed(seed_email()))

    digest.send(REVIEW_URL)

    message = sent_messages[0]
    assert "1 waiting for you" in message
    assert "Oksana Palenko" in message
    assert "March invoice" in message
    assert f"({REVIEW_URL})" in message


def test_a_long_summary_is_shortened(client, seed_email, sent_messages):
    parked(analysed(seed_email(), summary="word " * 60))

    assert "…" in sent_messages[0] if digest.send(REVIEW_URL) else False


def test_a_quiet_period_produces_no_notification(client, sent_messages):
    result = digest.send(REVIEW_URL)

    assert result["sent"] is False
    assert result["reason"] == "nothing to report"
    assert sent_messages == []


def test_the_same_message_is_not_reported_twice(client, seed_email, sent_messages):
    emails.finish(analysed(seed_email()), final_action="filed", final_reply="", resolved_by="ai")
    digest.send(REVIEW_URL)

    second = digest.send(REVIEW_URL)

    assert second["arrived"] == 0
    assert len(sent_messages) == 1


def test_something_still_waiting_is_repeated_in_the_next_digest(client, seed_email, sent_messages):
    parked(analysed(seed_email()))
    digest.send(REVIEW_URL)

    second = digest.send(REVIEW_URL)

    assert second["arrived"] == 0
    assert second["waiting"] == 1
    assert "1 waiting for you" in sent_messages[1]


def test_headers_only_messages_are_reported_as_a_count(client, seed_email, sent_messages):
    from service.mail.message import PREFILTER_BULK

    seed_email(
        message_id="<n@news.example>", thread_key="<n@news.example>", prefilter=PREFILTER_BULK
    )

    result = digest.send(REVIEW_URL)

    assert result["handled"] == {"filed from headers": 1}
    assert "1 filed from headers" in sent_messages[0]


def test_the_endpoint_reports_what_it_sent(client, seed_email, sent_messages):
    parked(analysed(seed_email()))

    payload = client.post("/digest", json={"review_url": REVIEW_URL}).json()

    assert payload["sent"] is True
    assert payload["waiting"] == 1


def test_the_preview_does_not_send_anything(client, seed_email, sent_messages):
    parked(analysed(seed_email()))

    payload = client.get("/api/digest/preview").json()

    assert payload["waiting"] == 1
    assert "waiting for you" in payload["message"]
    assert sent_messages == []
    # Nothing was marked as reported, so the real digest still has it.
    assert digest.collect()["arrived"] == 1
