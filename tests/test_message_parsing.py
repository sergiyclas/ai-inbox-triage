"""Header-level decisions and body extraction, all without touching the model."""

from __future__ import annotations

from email.message import EmailMessage

import pytest

from service.mail import message as parser


def build(
    *,
    sender="Oksana Palenko <oksana@client.example>",
    subject="March invoice",
    plain="Could you send the invoice for March?",
    html=None,
    headers=None,
    date="Tue, 3 Mar 2026 09:15:00 +0200",
) -> bytes:
    email = EmailMessage()
    email["From"] = sender
    email["To"] = "me@example.com"
    email["Subject"] = subject
    email["Message-ID"] = "<abc123@client.example>"
    if date:
        email["Date"] = date
    for name, value in (headers or {}).items():
        email[name] = value
    if html is None:
        email.set_content(plain)
    else:
        email.set_content(plain or "")
        email.add_alternative(html, subtype="html")
    return email.as_bytes()


def test_parses_the_fields_the_service_cares_about():
    email = parser.parse(build())

    assert email.sender == "oksana@client.example"
    assert email.sender_name == "Oksana Palenko"
    assert email.subject == "March invoice"
    assert "invoice for March" in email.body
    assert email.received_at.startswith("2026-03-03T07:15:00")
    assert email.prefilter is None
    assert email.needs_analysis is True
    assert email.can_reply is True


def test_decodes_an_encoded_subject():
    raw = build(subject="=?utf-8?B?0J/RltC00YLQstC10YDQtNC20LXQvdC90Y8=?=")

    assert parser.parse(raw).subject == "Підтвердження"


def test_falls_back_to_the_html_part_when_there_is_no_plain_text():
    raw = build(
        plain="",
        html="<html><head><style>p{color:red}</style></head>"
        "<body><p>Hello there</p><p>Second line</p></body></html>",
    )

    body = parser.parse(raw).body

    assert "Hello there" in body
    assert "Second line" in body
    assert "color:red" not in body


def test_a_long_body_is_truncated_before_it_reaches_the_model():
    raw = build(plain="x" * (parser.MAX_BODY_CHARS + 500))

    body = parser.parse(raw).body

    assert len(body) <= parser.MAX_BODY_CHARS + len("\n[truncated]")
    assert body.endswith("[truncated]")


def test_a_missing_date_header_does_not_break_parsing():
    assert parser.parse(build(date=None)).received_at


def test_the_thread_key_follows_the_references_chain():
    raw = build(headers={"References": "<root@example> <second@example>"})

    assert parser.parse(raw).thread_key == "<root@example>"


def test_a_first_message_threads_on_its_own_id():
    assert parser.parse(build()).thread_key == "<abc123@client.example>"


@pytest.mark.parametrize(
    ("headers", "sender", "expected"),
    [
        ({"List-Unsubscribe": "<https://x.example/u>"}, None, parser.PREFILTER_BULK),
        ({"List-Id": "news.example"}, None, parser.PREFILTER_BULK),
        ({"Precedence": "bulk"}, None, parser.PREFILTER_BULK),
        ({"Auto-Submitted": "auto-replied"}, None, parser.PREFILTER_AUTOMATED),
        ({}, "noreply@bank.example", parser.PREFILTER_NO_REPLY),
        ({}, "mailer-daemon@mail.example", parser.PREFILTER_NO_REPLY),
        ({"Auto-Submitted": "no"}, None, None),
    ],
)
def test_headers_decide_how_much_attention_a_message_gets(headers, sender, expected):
    raw = build(headers=headers, **({"sender": sender} if sender else {}))

    assert parser.parse(raw).prefilter == expected


def test_our_own_message_is_ignored_completely():
    email = parser.parse(build(sender="me@example.com"), own_address="ME@example.com")

    assert email.prefilter == parser.PREFILTER_SELF
    assert email.needs_analysis is False
    assert email.can_reply is False


def test_bulk_mail_is_archived_without_being_analysed():
    email = parser.parse(build(headers={"List-Unsubscribe": "<https://x.example/u>"}))

    assert email.needs_analysis is False
    assert email.can_reply is False


def test_an_automated_notification_is_summarised_but_never_answered():
    email = parser.parse(build(headers={"Auto-Submitted": "auto-generated"}))

    assert email.needs_analysis is True
    assert email.can_reply is False
