"""Who decides: the machine or a person.

The gate is on consequence, not on doubt. A misfiled newsletter costs nothing,
so it is filed without asking. A reply that touches money goes to a person even
when the model is completely sure of itself.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from service.config import get_settings
from service.mail.message import NEVER_REPLY

logger = logging.getLogger(__name__)

MODE_AUTO = "auto"
MODE_AUTO_IF_CONFIDENT = "auto_if_confident"
MODE_ALWAYS_HUMAN = "always_human"

DECISION_AUTO = "auto"
DECISION_APPROVE = "approve"

DEFAULT_POLICY: dict[str, Any] = {
    "auto_send_enabled": False,
    "confidence_threshold": 0.8,
    "max_auto_sends_per_hour": 10,
    "rules": [{"category": "*", "mode": MODE_ALWAYS_HUMAN}],
    "never_auto_send": {"body_patterns": []},
}


@dataclass(frozen=True)
class Decision:
    decision: str
    reason: str

    @property
    def is_auto(self) -> bool:
        return self.decision == DECISION_AUTO


@lru_cache
def load() -> dict[str, Any]:
    path = get_settings().policy_path
    if not path.exists():
        logger.warning("No policy file at %s, defaulting to always_human", path)
        return DEFAULT_POLICY
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.error("Unreadable policy at %s (%s), defaulting to always_human", path, exc)
        return DEFAULT_POLICY
    return {**DEFAULT_POLICY, **loaded}


@lru_cache
def _compiled_patterns() -> tuple[re.Pattern[str], ...]:
    raw = load().get("never_auto_send", {}).get("body_patterns", [])
    compiled = []
    for pattern in raw:
        try:
            compiled.append(re.compile(pattern, re.IGNORECASE))
        except re.error as exc:
            logger.error("Ignoring unusable policy pattern %r: %s", pattern, exc)
    return tuple(compiled)


def mode_for(category: str) -> str:
    for rule in load().get("rules", []):
        if rule.get("category") in (category, "*"):
            return str(rule.get("mode", MODE_ALWAYS_HUMAN))
    return MODE_ALWAYS_HUMAN


def sensitive_match(text: str) -> str | None:
    """The pattern that makes this message too consequential to answer alone."""
    for pattern in _compiled_patterns():
        if pattern.search(text):
            return pattern.pattern
    return None


def decide(email: dict[str, Any], *, auto_sends_last_hour: int = 0) -> Decision:
    """Decide whether the proposed action may be carried out without asking."""
    policy = load()
    action = email.get("proposed_action") or "label_only"
    category = email.get("category") or "other"
    confidence = float(email.get("confidence") or 0.0)

    if action == "escalate":
        return Decision(DECISION_APPROVE, "the model could not answer this on its own")

    sends_mail = action == "reply"

    if sends_mail and email.get("prefilter") in NEVER_REPLY:
        return Decision(DECISION_APPROVE, "the sender cannot receive replies")

    if sends_mail and not policy["auto_send_enabled"]:
        return Decision(DECISION_APPROVE, "auto-send is switched off")

    if sends_mail:
        hit = sensitive_match(f"{email.get('subject', '')}\n{email.get('body', '')}")
        if hit:
            return Decision(DECISION_APPROVE, f"the message matches {hit!r}")
        limit = int(policy["max_auto_sends_per_hour"])
        if auto_sends_last_hour >= limit:
            return Decision(
                DECISION_APPROVE, f"{auto_sends_last_hour} replies already sent this hour"
            )

    mode = mode_for(category)
    if mode == MODE_ALWAYS_HUMAN:
        return Decision(DECISION_APPROVE, f"{category} is always reviewed by a person")
    if mode == MODE_AUTO:
        return Decision(DECISION_AUTO, f"{category} is handled automatically")

    threshold = float(policy["confidence_threshold"])
    if confidence >= threshold:
        return Decision(DECISION_AUTO, f"confidence {confidence:.2f} at or above {threshold}")
    return Decision(DECISION_APPROVE, f"confidence {confidence:.2f} below {threshold}")


def reload() -> None:
    """Forget the cached policy. Used by the tests and after editing the file."""
    load.cache_clear()
    _compiled_patterns.cache_clear()


def describe() -> dict[str, Any]:
    policy = load()
    return {
        "path": str(get_settings().policy_path),
        "auto_send_enabled": policy["auto_send_enabled"],
        "confidence_threshold": policy["confidence_threshold"],
        "max_auto_sends_per_hour": policy["max_auto_sends_per_hour"],
        "rules": policy["rules"],
        "never_auto_send_patterns": len(_compiled_patterns()),
    }


__all__ = [
    "DECISION_APPROVE",
    "DECISION_AUTO",
    "Decision",
    "decide",
    "describe",
    "load",
    "mode_for",
    "reload",
    "sensitive_match",
]
