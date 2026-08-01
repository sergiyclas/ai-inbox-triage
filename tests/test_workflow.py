"""End-to-end behaviour of the endpoints the n8n workflow calls."""

from __future__ import annotations

import pytest

from service.llm.classifier import Classification, ClassificationError

RESUME_URL = "http://n8n:5678/webhook-waiting/42"


class FakeResponse:
    def raise_for_status(self):
        return None


@pytest.fixture
def resume_calls(monkeypatch):
    """Capture the request that resumes the paused n8n execution."""
    calls = []

    def fake_post(url, json=None, timeout=None):
        calls.append({"url": url, "json": json})
        return FakeResponse()

    monkeypatch.setattr("service.api.routes.httpx.post", fake_post)
    return calls


def stub_classifier(monkeypatch, **overrides):
    values = {
        "category": "billing",
        "priority": "high",
        "confidence": 0.95,
        "reasoning": "The customer reports a duplicate charge.",
    }
    values.update(overrides)
    monkeypatch.setattr(
        "service.api.routes.classify",
        lambda subject, body: Classification(**values),
    )
    return values


def post_ticket(client, subject="I was charged twice", body="My card shows two charges."):
    return client.post("/classify", json={"subject": subject, "body": body})


def test_confident_ticket_is_marked_for_automatic_routing(client, monkeypatch):
    stub_classifier(monkeypatch, confidence=0.95)

    response = post_ticket(client)

    assert response.status_code == 200
    payload = response.json()
    assert payload["ticket_id"] == 1
    assert payload["category"] == "billing"
    assert payload["threshold"] == 0.8
    assert payload["needs_review"] is False


def test_unsure_ticket_is_marked_for_review(client, monkeypatch):
    stub_classifier(monkeypatch, category="other", confidence=0.42)

    payload = post_ticket(client, subject="something is wrong").json()

    assert payload["needs_review"] is True


def test_confidence_exactly_at_the_threshold_routes_automatically(client, monkeypatch):
    stub_classifier(monkeypatch, confidence=0.8)

    assert post_ticket(client).json()["needs_review"] is False


def test_threshold_comes_from_the_environment(client, monkeypatch):
    from service.config import get_settings

    monkeypatch.setenv("CONFIDENCE_THRESHOLD", "0.99")
    get_settings.cache_clear()
    stub_classifier(monkeypatch, confidence=0.95)

    payload = post_ticket(client).json()

    assert payload["threshold"] == 0.99
    assert payload["needs_review"] is True


def test_classifier_failure_returns_502_with_the_reason(client, monkeypatch):
    def explode(subject, body):
        raise ClassificationError("Anthropic API error: overloaded")

    monkeypatch.setattr("service.api.routes.classify", explode)

    response = post_ticket(client)

    assert response.status_code == 502
    assert "overloaded" in response.json()["detail"]


def test_automatic_branch_resolves_and_reports_notification_state(client, monkeypatch):
    stub_classifier(monkeypatch)
    ticket_id = post_ticket(client).json()["ticket_id"]

    response = client.post(
        "/resolve",
        json={
            "ticket_id": ticket_id,
            "category": "billing",
            "priority": "high",
            "resolved_by": "ai",
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "ticket_id": ticket_id,
        "status": "resolved",
        "category": "billing",
        "priority": "high",
        "resolved_by": "ai",
        "notified": False,
    }
    summary = client.get("/api/stats").json()["summary"]
    assert summary["resolved_by_ai"] == 1
    assert summary["resolved_by_human"] == 0


def test_human_branch_reassigns_the_category_and_resumes_the_workflow(
    client, monkeypatch, resume_calls
):
    stub_classifier(monkeypatch, category="other", confidence=0.4)
    ticket_id = post_ticket(client, subject="something is wrong with my thing").json()[
        "ticket_id"
    ]

    assert (
        client.post(
            "/approvals", json={"ticket_id": ticket_id, "resume_url": RESUME_URL}
        ).status_code
        == 200
    )
    pending = client.get("/api/approvals").json()["pending"]
    assert [ticket["id"] for ticket in pending] == [ticket_id]

    decision = client.post(
        f"/api/approvals/{ticket_id}", json={"category": "technical", "priority": "medium"}
    )

    assert decision.status_code == 200
    assert resume_calls == [
        {
            "url": RESUME_URL,
            "json": {
                "ticket_id": ticket_id,
                "category": "technical",
                "priority": "medium",
                "resolved_by": "human",
            },
        }
    ]

    client.post("/resolve", json=resume_calls[0]["json"])

    summary = client.get("/api/stats").json()["summary"]
    assert summary["resolved_by_human"] == 1
    assert summary["pending"] == 0
    assert summary["by_category"] == {"technical": 1}


def test_a_ticket_cannot_be_approved_twice(client, monkeypatch, resume_calls):
    stub_classifier(monkeypatch, confidence=0.4)
    ticket_id = post_ticket(client).json()["ticket_id"]
    client.post("/approvals", json={"ticket_id": ticket_id, "resume_url": RESUME_URL})
    client.post(f"/api/approvals/{ticket_id}", json={"category": "billing", "priority": "low"})
    client.post(
        "/resolve",
        json={
            "ticket_id": ticket_id,
            "category": "billing",
            "priority": "low",
            "resolved_by": "human",
        },
    )

    again = client.post(
        f"/api/approvals/{ticket_id}", json={"category": "spam", "priority": "low"}
    )

    assert again.status_code == 409
    assert len(resume_calls) == 1


def test_resume_failure_is_reported_instead_of_silently_dropped(client, monkeypatch):
    import httpx

    stub_classifier(monkeypatch, confidence=0.4)
    ticket_id = post_ticket(client).json()["ticket_id"]
    client.post("/approvals", json={"ticket_id": ticket_id, "resume_url": RESUME_URL})

    def refuse(url, json=None, timeout=None):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr("service.api.routes.httpx.post", refuse)

    response = client.post(
        f"/api/approvals/{ticket_id}", json={"category": "billing", "priority": "low"}
    )

    assert response.status_code == 502
    assert "could not resume" in response.json()["detail"]
    assert client.get("/api/approvals").json()["pending"][0]["id"] == ticket_id


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/approvals", {"ticket_id": 999, "resume_url": RESUME_URL}),
        (
            "/resolve",
            {
                "ticket_id": 999,
                "category": "billing",
                "priority": "low",
                "resolved_by": "ai",
            },
        ),
    ],
)
def test_unknown_ticket_is_a_404(client, path, payload):
    assert client.post(path, json=payload).status_code == 404


def test_resolve_rejects_a_category_outside_the_schema(client, monkeypatch):
    stub_classifier(monkeypatch)
    ticket_id = post_ticket(client).json()["ticket_id"]

    response = client.post(
        "/resolve",
        json={
            "ticket_id": ticket_id,
            "category": "urgent",
            "priority": "low",
            "resolved_by": "ai",
        },
    )

    assert response.status_code == 422


def test_stats_counts_categories_and_average_confidence(client, monkeypatch):
    for index, (category, confidence) in enumerate(
        [("billing", 0.9), ("billing", 0.8), ("spam", 1.0)], start=1
    ):
        stub_classifier(monkeypatch, category=category, confidence=confidence)
        post_ticket(client, subject=f"Ticket {index}")
        client.post(
            "/resolve",
            json={
                "ticket_id": index,
                "category": category,
                "priority": "low",
                "resolved_by": "ai",
            },
        )

    summary = client.get("/api/stats").json()["summary"]

    assert summary["total"] == 3
    assert summary["by_category"] == {"billing": 2, "spam": 1}
    assert summary["average_confidence"] == 0.9
    assert summary["resolved"] == 3


def test_health_reports_configuration_without_calling_the_model(client):
    payload = client.get("/health").json()

    assert payload["status"] == "ok"
    assert payload["anthropic_configured"] is True
    assert payload["telegram_configured"] is False
    assert payload["confidence_threshold"] == 0.8


def test_pages_are_served(client):
    assert client.get("/approvals").status_code == 200
    assert client.get("/stats").status_code == 200
    assert client.get("/", follow_redirects=False).headers["location"] == "/approvals"
