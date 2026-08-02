"""What the analyser accepts from the model, and what it refuses to accept."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from service.llm import analyzer
from service.llm.analyzer import ANALYZE_TOOL, AnalysisError, parse_response
from service.mail import message as parser

VALID = {
    "summary": "A client asks for the March invoice.",
    "category": "client",
    "needs_reply": True,
    "urgency": "today",
    "proposed_action": "reply",
    "confidence": 0.91,
    "reasoning": "A direct request from a known client.",
}
DRAFT = "Hi Oksana, the March invoice is attached."


def tool_use(**overrides):
    payload = {**VALID, **overrides}
    block = SimpleNamespace(type="tool_use", name=ANALYZE_TOOL["name"], input=payload)
    return SimpleNamespace(content=[block])


def test_parses_a_forced_tool_call():
    result = parse_response(tool_use())

    assert result.category == "client"
    assert result.needs_reply is True
    assert result.confidence == 0.91
    # The triage call never carries prose: the draft arrives from a second call.
    assert result.draft_reply == ""


def test_a_draft_is_fetched_only_when_a_reply_should_go_out(monkeypatch):
    drafted = []
    monkeypatch.setattr(analyzer, "_triage", lambda prompt: parse_response(tool_use()))
    monkeypatch.setattr(analyzer, "_draft", lambda prompt: drafted.append(prompt) or DRAFT)

    result = analyzer.analyze({"prefilter": None, "body": "b", "subject": "s"})

    assert result.draft_reply == DRAFT
    assert len(drafted) == 1


def test_no_draft_call_is_made_for_a_message_that_needs_no_reply(monkeypatch):
    def fail(prompt):
        raise AssertionError("the drafting call must not happen")

    monkeypatch.setattr(
        analyzer, "_triage", lambda prompt: parse_response(tool_use(proposed_action="archive"))
    )
    monkeypatch.setattr(analyzer, "_draft", fail)

    assert analyzer.analyze({"prefilter": None}).draft_reply == ""


def test_an_empty_draft_turns_the_reply_into_an_escalation(monkeypatch):
    monkeypatch.setattr(analyzer, "_triage", lambda prompt: parse_response(tool_use()))
    monkeypatch.setattr(analyzer, "_draft", lambda prompt: "   ")

    result = analyzer.analyze({"prefilter": None})

    assert result.proposed_action == "escalate"
    assert result.needs_reply is True
    assert result.draft_reply == ""


def test_the_drafting_call_is_skipped_for_an_unanswerable_sender(monkeypatch):
    def fail(prompt):
        raise AssertionError("the drafting call must not happen")

    monkeypatch.setattr(analyzer, "_triage", lambda prompt: parse_response(tool_use()))
    monkeypatch.setattr(analyzer, "_draft", fail)

    result = analyzer.analyze({"prefilter": parser.PREFILTER_NO_REPLY})

    assert result.proposed_action == "label_only"
    assert result.draft_reply == ""


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("category", "urgent", "unknown category"),
        ("urgency", "immediately", "unknown urgency"),
        ("proposed_action", "forward", "unknown action"),
    ],
)
def test_values_outside_the_schema_are_refused(field, value, match):
    with pytest.raises(AnalysisError, match=match):
        parse_response(tool_use(**{field: value}))


def test_a_partial_tool_call_is_refused():
    block = SimpleNamespace(
        type="tool_use", name=ANALYZE_TOOL["name"], input={"summary": "hi"}
    )

    with pytest.raises(AnalysisError, match="incomplete analysis"):
        parse_response(SimpleNamespace(content=[block]))


def test_a_response_without_a_tool_call_is_refused():
    text = SimpleNamespace(type="text", text="This looks like a client email")

    with pytest.raises(AnalysisError, match="no analyze_email tool call"):
        parse_response(SimpleNamespace(content=[text]))


def test_confidence_is_clamped_to_a_probability():
    assert parse_response(tool_use(confidence=1.8)).confidence == 1.0
    assert parse_response(tool_use(confidence=-1)).confidence == 0.0


@pytest.mark.parametrize(
    "prefilter",
    [parser.PREFILTER_NO_REPLY, parser.PREFILTER_AUTOMATED, parser.PREFILTER_BULK],
)
def test_a_draft_for_an_unanswerable_sender_is_dropped(prefilter):
    """The headers overrule the model: these senders never get an answer."""
    analysis = replace(parse_response(tool_use()), draft_reply=DRAFT)

    guarded = analyzer.enforce_reply_ban(analysis, prefilter)

    assert guarded.needs_reply is False
    assert guarded.draft_reply == ""
    assert guarded.proposed_action != "reply"


def test_an_ordinary_sender_keeps_the_draft():
    analysis = parse_response(tool_use())

    assert analyzer.enforce_reply_ban(analysis, None) == analysis


def test_the_prompt_carries_the_thread_and_the_reply_ban():
    email = {
        "sender": "oksana@client.example",
        "sender_name": "Oksana",
        "recipients": "me@example.com",
        "received_at": "2026-03-03T07:15:00+00:00",
        "subject": "March invoice",
        "body": "Where is it?",
        "prefilter": parser.PREFILTER_NO_REPLY,
    }
    history = [{"sender": "oksana@client.example", "body": "Please send the invoice.", "final_reply": "Sending it today."}]

    prompt = analyzer.build_prompt(email, history)

    assert "Earlier in this thread" in prompt
    assert "Please send the invoice." in prompt
    assert "we replied: Sending it today." in prompt
    assert "cannot receive replies" in prompt
    assert "Subject: March invoice" in prompt


def test_the_tool_schema_is_strict():
    schema = ANALYZE_TOOL["input_schema"]

    assert ANALYZE_TOOL["strict"] is True
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])


def test_analysis_is_stored_and_returned(client, monkeypatch, seed_email):
    email_id = seed_email()
    monkeypatch.setattr(
        "service.api.mailbox.analyze",
        lambda email, history: replace(parse_response(tool_use()), draft_reply=DRAFT),
    )

    payload = client.post(f"/emails/{email_id}/analyze").json()

    assert payload["category"] == "client"
    assert payload["draft_reply"].startswith("Hi Oksana")
    # A client reply is always reviewed by a person, so the email is parked.
    assert payload["decision"] == "approve"

    stored = client.get(f"/api/emails/{email_id}").json()
    assert stored["status"] == "pending"
    assert stored["needs_reply"] == 1
    assert stored["summary"] == VALID["summary"]
    assert stored["decision_reason"]


def test_a_model_failure_is_reported_as_502(client, monkeypatch, seed_email):
    email_id = seed_email()

    def explode(email, history):
        raise AnalysisError("Anthropic API error: overloaded")

    monkeypatch.setattr("service.api.mailbox.analyze", explode)

    response = client.post(f"/emails/{email_id}/analyze")

    assert response.status_code == 502
    assert "overloaded" in response.json()["detail"]


def test_analysing_an_unknown_email_is_a_404(client):
    assert client.post("/emails/999/analyze").status_code == 404
