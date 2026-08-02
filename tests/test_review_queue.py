"""What a person sees, what they can decide, and what that does to the paused run."""

from __future__ import annotations

import httpx
import pytest

from service.storage import emails

RESUME_URL = "http://n8n:5678/webhook-waiting/42"


class Accepted:
    def raise_for_status(self):
        return None


@pytest.fixture
def resume_calls(monkeypatch):
    calls = []

    def fake_post(url, json=None, timeout=None):
        calls.append({"url": url, "json": json})
        return Accepted()

    monkeypatch.setattr("service.api.review.httpx.post", fake_post)
    return calls


@pytest.fixture
def waiting(client, seed_email):
    """An analysed email with a draft, parked for review."""

    def factory(**analysis):
        email_id = seed_email()
        emails.save_analysis(
            email_id,
            summary="A client asks for the March invoice.",
            category=analysis.get("category", "client"),
            needs_reply=True,
            urgency="today",
            proposed_action=analysis.get("proposed_action", "reply"),
            draft_reply=analysis.get("draft_reply", "Hi Oksana, sending it today."),
            confidence=0.9,
            reasoning="A direct request.",
        )
        emails.save_decision(email_id, "approve", "client is always reviewed by a person")
        assert client.post(
            f"/emails/{email_id}/approvals", json={"resume_url": RESUME_URL}
        ).status_code == 200
        return email_id

    return factory


def test_the_queue_shows_why_each_email_is_held(client, waiting):
    email_id = waiting()

    pending = client.get("/api/approvals").json()["pending"]

    assert [item["id"] for item in pending] == [email_id]
    assert pending[0]["decision_reason"] == "client is always reviewed by a person"
    assert pending[0]["summary"]
    assert pending[0]["draft_reply"]


def test_sending_carries_the_reviewer_authority(client, waiting, resume_calls):
    email_id = waiting()

    client.post(f"/api/approvals/{email_id}", json={"verdict": "send"})

    assert resume_calls[0]["url"] == RESUME_URL
    assert resume_calls[0]["json"]["resolved_by"] == "human"
    assert resume_calls[0]["json"]["action"] == "reply"


def test_an_edited_draft_is_what_gets_resumed(client, waiting, resume_calls):
    email_id = waiting()

    client.post(
        f"/api/approvals/{email_id}", json={"verdict": "send", "reply": "Rewritten by hand"}
    )

    assert resume_calls[0]["json"]["reply"] == "Rewritten by hand"


def test_saving_to_drafts_does_not_carry_send_authority(client, waiting, resume_calls):
    """Parking a draft is not the same as a person choosing to put mail on the wire."""
    email_id = waiting()

    client.post(f"/api/approvals/{email_id}", json={"verdict": "draft"})

    assert resume_calls[0]["json"]["resolved_by"] == "ai"


def test_dismissing_an_email_sends_nothing(client, waiting, resume_calls):
    email_id = waiting()

    client.post(f"/api/approvals/{email_id}", json={"verdict": "skip"})

    assert resume_calls[0]["json"]["action"] == "label_only"
    assert resume_calls[0]["json"]["reply"] == ""


def test_a_failed_resume_leaves_the_email_in_the_queue(client, waiting, monkeypatch):
    email_id = waiting()

    def refuse(url, json=None, timeout=None):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr("service.api.review.httpx.post", refuse)

    response = client.post(f"/api/approvals/{email_id}", json={"verdict": "send"})

    assert response.status_code == 502
    assert client.get("/api/approvals").json()["pending"][0]["id"] == email_id


def test_the_same_email_cannot_be_decided_twice(client, waiting, resume_calls):
    email_id = waiting()
    client.post(f"/api/approvals/{email_id}", json={"verdict": "send"})
    client.post(
        f"/emails/{email_id}/execute",
        json={"resolved_by": "human", "action": "label_only"},
    )

    again = client.post(f"/api/approvals/{email_id}", json={"verdict": "send"})

    assert again.status_code == 409
    assert len(resume_calls) == 1


def test_an_unusable_verdict_is_rejected(client, waiting):
    email_id = waiting()

    assert client.post(f"/api/approvals/{email_id}", json={"verdict": "shred"}).status_code == 422


def test_parking_an_unknown_email_is_a_404(client):
    response = client.post("/emails/999/approvals", json={"resume_url": RESUME_URL})

    assert response.status_code == 404


def test_the_overview_counts_what_happened(client, waiting, resume_calls, seed_email):
    handled = seed_email(message_id="<auto@x.example>", thread_key="<auto@x.example>")
    emails.save_analysis(
        handled,
        summary="A newsletter.",
        category="newsletter",
        needs_reply=False,
        urgency="none",
        proposed_action="archive",
        draft_reply="",
        confidence=0.99,
        reasoning="Mass mailing.",
    )
    emails.finish(handled, final_action="filed", final_reply="", resolved_by="ai")
    waiting()

    payload = client.get("/api/overview").json()

    assert payload["summary"]["total"] == 2
    assert payload["summary"]["pending"] == 1
    assert payload["summary"]["handled_automatically"] == 1
    assert payload["summary"]["by_category"] == {"client": 1, "newsletter": 1}
    assert payload["policy"]["auto_send_enabled"] is False
    assert len(payload["recent"]) == 2


def test_health_reports_the_posture_without_calling_anything(client):
    payload = client.get("/health").json()

    assert payload["status"] == "ok"
    assert payload["mailbox_configured"] is True
    assert payload["auto_send_enabled"] is False
    assert payload["archive_enabled"] is False


def test_the_pages_are_served(client):
    assert client.get("/review").status_code == 200
    assert client.get("/inbox").status_code == 200
    assert client.get("/", follow_redirects=False).headers["location"] == "/review"
