from __future__ import annotations

from types import SimpleNamespace

import pytest

from service.llm.classifier import (
    CLASSIFY_TOOL,
    ClassificationError,
    parse_response,
)


def tool_use(**payload):
    block = SimpleNamespace(type="tool_use", name=CLASSIFY_TOOL["name"], input=payload)
    return SimpleNamespace(content=[block])


def test_parses_a_forced_tool_call():
    message = tool_use(
        category="billing",
        priority="high",
        confidence=0.93,
        reasoning="  Customer was charged twice.  ",
    )

    result = parse_response(message)

    assert result.category == "billing"
    assert result.priority == "high"
    assert result.confidence == 0.93
    assert result.reasoning == "Customer was charged twice."


def test_ignores_text_blocks_before_the_tool_call():
    text = SimpleNamespace(type="text", text="Let me look at this ticket.")
    call = SimpleNamespace(
        type="tool_use",
        name=CLASSIFY_TOOL["name"],
        input={
            "category": "spam",
            "priority": "low",
            "confidence": 0.99,
            "reasoning": "Unsolicited marketing.",
        },
    )

    result = parse_response(SimpleNamespace(content=[text, call]))

    assert result.category == "spam"


@pytest.mark.parametrize(("raw", "expected"), [(1.4, 1.0), (-0.2, 0.0), ("0.55", 0.55)])
def test_confidence_is_clamped_to_a_probability(raw, expected):
    result = parse_response(
        tool_use(category="other", priority="low", confidence=raw, reasoning="n/a")
    )

    assert result.confidence == expected


def test_rejects_a_category_outside_the_schema():
    message = tool_use(
        category="urgent", priority="low", confidence=0.9, reasoning="n/a"
    )

    with pytest.raises(ClassificationError, match="unknown category"):
        parse_response(message)


def test_rejects_a_priority_outside_the_schema():
    message = tool_use(
        category="billing", priority="critical", confidence=0.9, reasoning="n/a"
    )

    with pytest.raises(ClassificationError, match="unknown priority"):
        parse_response(message)


def test_rejects_a_partial_tool_call():
    message = tool_use(category="billing", priority="low")

    with pytest.raises(ClassificationError, match="incomplete classification"):
        parse_response(message)


def test_rejects_a_response_without_a_tool_call():
    message = SimpleNamespace(content=[SimpleNamespace(type="text", text="billing")])

    with pytest.raises(ClassificationError, match="no classify_ticket tool call"):
        parse_response(message)


def test_tool_schema_is_strict():
    schema = CLASSIFY_TOOL["input_schema"]

    assert CLASSIFY_TOOL["strict"] is True
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])
