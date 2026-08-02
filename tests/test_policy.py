"""The gate is on consequence, not on doubt."""

from __future__ import annotations

import json

import pytest

from service import policy
from service.mail import message as parser


@pytest.fixture(autouse=True)
def fresh_policy():
    policy.reload()
    yield
    policy.reload()


@pytest.fixture
def custom_policy(tmp_path, monkeypatch):
    from service.config import get_settings

    def write(**overrides):
        document = {
            "auto_send_enabled": True,
            "confidence_threshold": 0.8,
            "max_auto_sends_per_hour": 10,
            "rules": [
                {"category": "newsletter", "mode": "auto"},
                {"category": "recruiter", "mode": "auto_if_confident"},
                {"category": "client", "mode": "always_human"},
                {"category": "*", "mode": "always_human"},
            ],
            "never_auto_send": {"body_patterns": ["\\biban\\b"]},
        }
        document.update(overrides)
        path = tmp_path / "policy.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        monkeypatch.setenv("POLICY_PATH", str(path))
        get_settings.cache_clear()
        policy.reload()

    return write


def email(**overrides):
    base = {
        "category": "recruiter",
        "proposed_action": "reply",
        "confidence": 0.95,
        "subject": "Role",
        "body": "Are you open to a chat?",
        "prefilter": None,
    }
    return {**base, **overrides}


def test_the_shipped_policy_never_sends_mail_on_its_own():
    """auto_send_enabled is off by default, so nothing leaves without a person."""
    assert policy.load()["auto_send_enabled"] is False
    assert policy.decide(email()).decision == "approve"


def test_a_cheap_action_is_taken_without_asking(custom_policy):
    custom_policy()

    decision = policy.decide(email(category="newsletter", proposed_action="archive"))

    assert decision.is_auto
    assert "automatically" in decision.reason


def test_a_client_reply_is_reviewed_even_when_the_model_is_certain(custom_policy):
    custom_policy()

    decision = policy.decide(email(category="client", confidence=1.0))

    assert decision.decision == "approve"
    assert "always reviewed" in decision.reason


def test_a_confident_recruiter_reply_goes_out_on_its_own(custom_policy):
    custom_policy()

    assert policy.decide(email(confidence=0.95)).is_auto


def test_an_unsure_recruiter_reply_waits(custom_policy):
    custom_policy()

    decision = policy.decide(email(confidence=0.5))

    assert decision.decision == "approve"
    assert "below" in decision.reason


def test_confidence_exactly_at_the_threshold_goes_out(custom_policy):
    custom_policy()

    assert policy.decide(email(confidence=0.8)).is_auto


def test_money_in_the_message_beats_any_confidence(custom_policy):
    custom_policy()

    decision = policy.decide(
        email(confidence=1.0, body="Our IBAN changed, please use the new one.")
    )

    assert decision.decision == "approve"
    assert "iban" in decision.reason


def test_the_kill_switch_stops_every_outgoing_reply(custom_policy):
    custom_policy(auto_send_enabled=False)

    decision = policy.decide(email(confidence=1.0))

    assert decision.decision == "approve"
    assert decision.reason == "auto-send is switched off"


def test_the_kill_switch_does_not_block_filing(custom_policy):
    """Archiving a newsletter sends nothing, so it is unaffected."""
    custom_policy(auto_send_enabled=False)

    assert policy.decide(email(category="newsletter", proposed_action="archive")).is_auto


def test_a_burst_of_replies_is_capped(custom_policy):
    custom_policy(max_auto_sends_per_hour=3)

    assert policy.decide(email(), auto_sends_last_hour=2).is_auto
    capped = policy.decide(email(), auto_sends_last_hour=3)

    assert capped.decision == "approve"
    assert "already sent this hour" in capped.reason


def test_an_escalation_always_goes_to_a_person(custom_policy):
    custom_policy()

    decision = policy.decide(email(category="newsletter", proposed_action="escalate"))

    assert decision.decision == "approve"


def test_an_unanswerable_sender_never_gets_an_automatic_reply(custom_policy):
    custom_policy()

    decision = policy.decide(email(prefilter=parser.PREFILTER_NO_REPLY))

    assert decision.decision == "approve"
    assert "cannot receive replies" in decision.reason


def test_an_unknown_category_falls_through_to_a_person(custom_policy):
    custom_policy()

    assert policy.decide(email(category="mystery")).decision == "approve"


def test_a_missing_policy_file_is_the_safe_policy(tmp_path, monkeypatch):
    from service.config import get_settings

    monkeypatch.setenv("POLICY_PATH", str(tmp_path / "absent.json"))
    get_settings.cache_clear()
    policy.reload()

    assert policy.decide(email(confidence=1.0)).decision == "approve"


def test_a_broken_policy_file_is_the_safe_policy(tmp_path, monkeypatch):
    from service.config import get_settings

    path = tmp_path / "policy.json"
    path.write_text("{ not json", encoding="utf-8")
    monkeypatch.setenv("POLICY_PATH", str(path))
    get_settings.cache_clear()
    policy.reload()

    assert policy.decide(email(confidence=1.0)).decision == "approve"


def test_an_unusable_pattern_is_skipped_rather_than_crashing(custom_policy):
    custom_policy(never_auto_send={"body_patterns": ["([unclosed", "\\biban\\b"]})

    assert policy.sensitive_match("our IBAN changed") == "\\biban\\b"


def test_every_shipped_pattern_compiles():
    policy.reload()

    assert policy.describe()["never_auto_send_patterns"] == len(
        policy.load()["never_auto_send"]["body_patterns"]
    )
