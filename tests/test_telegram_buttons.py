"""The digest is not read-only: the buttons under it decide things."""

from __future__ import annotations

import pytest

from service import telegram_buttons
from service.storage import emails, state

REVIEW = "https://triage.example.com/review"
INBOX = "https://triage.example.com/inbox"


def waiting_email(email_id, *, draft="Sending it today.", who="Oksana Palenko"):
    return {"id": email_id, "draft_reply": draft, "sender_name": who}


def test_the_digest_only_offers_to_show_a_draft():
    """Approving a letter you cannot read is exactly what this avoids."""
    keyboard = telegram_buttons.build_keyboard([waiting_email(7)], REVIEW, INBOX)

    buttons = [button for row in keyboard for button in row if "callback_data" in button]

    assert [button["callback_data"] for button in buttons] == ["v:show:7"]
    assert buttons[0]["text"] == "👁 Oksana"
    assert not any("send" in button["callback_data"] for button in buttons)


def test_the_decisions_sit_under_the_draft_text():
    keyboard = telegram_buttons.decision_keyboard(
        {"id": 7, "draft_reply": "Sending it today."}
    )

    data = [button["callback_data"] for row in keyboard for button in row]
    assert data == ["v:send:7", "v:draft:7", "v:skip:7"]


def test_a_message_without_a_draft_can_only_be_dismissed():
    """There is nothing to send, so offering to send it would be a lie."""
    keyboard = telegram_buttons.decision_keyboard({"id": 7, "draft_reply": ""})

    assert [button["callback_data"] for row in keyboard for button in row] == ["v:skip:7"]


def test_the_rendered_draft_shows_the_text_and_how_to_change_it():
    body = telegram_buttons.render_draft(
        {
            "id": 7,
            "sender_name": "Oksana Palenko",
            "subject": "March invoice",
            "draft_reply": "Sending it today.",
        }
    )

    assert "Oksana Palenko" in body
    assert "Sending it today\." in body
    assert "/edit 7" in body
    assert "/add 7" in body


def test_the_links_are_always_the_last_row():
    keyboard = telegram_buttons.build_keyboard([waiting_email(7)], REVIEW, INBOX)

    footer = keyboard[-1]
    assert footer[0]["url"] == REVIEW
    assert footer[1]["url"] == INBOX


def test_a_long_queue_gets_buttons_for_the_first_few_and_a_link_for_the_rest():
    waiting = [waiting_email(index) for index in range(1, 13)]

    keyboard = telegram_buttons.build_keyboard(waiting, REVIEW, INBOX)
    shown = [button for row in keyboard for button in row if "callback_data" in button]

    assert len(shown) == telegram_buttons.MAX_BUTTON_ROWS
    assert "12" in keyboard[-1][0]["text"]


def test_a_decided_row_is_removed_from_the_keyboard():
    keyboard = telegram_buttons.decision_keyboard({"id": 7, "draft_reply": "x"})

    assert telegram_buttons.strip_row(keyboard, 7) == []


def test_a_local_setup_still_gets_its_buttons():
    keyboard = telegram_buttons.build_keyboard(
        [waiting_email(7)], "http://localhost:8501/review", "http://localhost:8501/inbox"
    )

    assert len(keyboard) == 1
    assert keyboard[0][0]["callback_data"] == "v:show:7"


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ("v:send:12", ("send", 12)),
        ("v:skip:3", ("skip", 3)),
        ("nonsense", None),
        ("v:send:notanumber", None),
        ("v:send", None),
    ],
)
def test_callback_data_is_parsed_strictly(data, expected):
    assert telegram_buttons.parse(data) == expected


@pytest.fixture
def tapped(monkeypatch):
    """Record what the service said back to Telegram."""
    calls = {"toasts": [], "keyboards": [], "edits": []}
    monkeypatch.setattr(
        telegram_buttons.notify, "acknowledge", lambda cid, text: calls["toasts"].append(text)
    )
    monkeypatch.setattr(
        telegram_buttons.notify,
        "replace_keyboard",
        lambda mid, keyboard: calls["keyboards"].append(keyboard),
    )
    monkeypatch.setattr(
        telegram_buttons.notify,
        "edit_message",
        lambda mid, text, keyboard=None: bool(calls["edits"].append(text)) or True,
    )
    return calls


def callback(email_id, verdict="send", keyboard=None):
    return {
        "id": "cb1",
        "data": f"v:{verdict}:{email_id}",
        "message": {
            "message_id": 55,
            "reply_markup": {"inline_keyboard": keyboard or []},
        },
    }


def test_a_tap_applies_the_verdict_and_reports_back(client, seed_email, monkeypatch, tapped):
    email_id = seed_email()
    emails.mark_awaiting(email_id, "http://n8n:5678/webhook-waiting/1")
    resumed = []
    monkeypatch.setattr(
        "service.verdict.httpx.post",
        lambda url, json=None, timeout=None: resumed.append(json) or _ok(),
    )
    keyboard = telegram_buttons.decision_keyboard({"id": email_id, "draft_reply": "x"})

    toast, announcement = telegram_buttons.handle(callback(email_id, keyboard=keyboard))

    assert resumed[0]["resolved_by"] == "human"
    assert "Sent to Oksana Palenko" in toast
    # The draft message becomes its own outcome, so nothing new is posted.
    assert announcement is None
    assert "Sent to Oksana Palenko" in tapped["edits"][0]
    assert tapped["keyboards"] == []


def test_a_tap_on_an_email_that_was_already_decided_says_so(client, seed_email, tapped):
    email_id = seed_email()

    toast, announcement = telegram_buttons.handle(callback(email_id))

    assert "not awaiting review" in toast
    assert "not awaiting review" in announcement


def test_a_tap_that_cannot_reach_n8n_says_so(client, seed_email, monkeypatch, tapped):
    import httpx

    email_id = seed_email()
    emails.mark_awaiting(email_id, "http://n8n:5678/webhook-waiting/1")

    def refuse(url, json=None, timeout=None):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr("service.verdict.httpx.post", refuse)

    assert "could not resume" in telegram_buttons.handle(callback(email_id))[0]


def test_the_poll_cursor_moves_so_a_tap_is_never_applied_twice(
    client, seed_email, monkeypatch, tapped
):
    from service.config import get_settings

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "-100")
    get_settings.cache_clear()
    email_id = seed_email()
    emails.mark_awaiting(email_id, "http://n8n:5678/webhook-waiting/1")
    monkeypatch.setattr(
        "service.verdict.httpx.post", lambda url, json=None, timeout=None: _ok()
    )
    updates = [{"update_id": 41, "callback_query": callback(email_id)}]
    monkeypatch.setattr(
        telegram_buttons.notify, "get_updates", lambda offset, limit=50, wait=0: [
            update for update in updates if update["update_id"] >= offset
        ]
    )

    first = telegram_buttons.poll()
    second = telegram_buttons.poll()

    assert first["handled"] == 1
    assert second["handled"] == 0
    assert state.get(telegram_buttons.OFFSET_KEY) == "42"


def test_polling_without_telegram_is_a_no_op(client, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    from service.config import get_settings

    get_settings.cache_clear()

    assert telegram_buttons.poll() == {"handled": 0, "reason": "telegram not configured"}


def _ok():
    """Patching httpx.post patches it for notify too, so this has to look real."""

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"ok": True, "result": {"message_id": 1}}

    return Response()


@pytest.mark.parametrize(
    ("url", "reachable"),
    [
        ("https://triage.example.com/review", True),
        ("http://mail.example.org/review", True),
        ("http://localhost:8501/review", False),
        ("http://127.0.0.1:8501/review", False),
        ("http://triage-api:8501/review", False),
        ("http://192.168.1.10/review", False),
        ("ftp://example.com/review", False),
    ],
)
def test_only_a_url_telegram_could_open_becomes_a_button(url, reachable):
    """Telegram answers 400 for a private URL, which would lose the whole digest."""
    assert telegram_buttons.is_public_url(url) is reachable




def test_showing_a_draft_posts_it_with_its_decisions(client, seed_email, monkeypatch):
    posted = []
    monkeypatch.setattr(
        telegram_buttons.notify,
        "send",
        lambda text, keyboard=None: bool(posted.append((text, keyboard))) or True,
    )
    email_id = seed_email()
    emails.save_analysis(
        email_id,
        summary="s",
        category="client",
        needs_reply=True,
        urgency="today",
        proposed_action="reply",
        draft_reply="Sending it today.",
        confidence=0.9,
        reasoning="r",
    )
    emails.mark_awaiting(email_id, "http://n8n:5678/webhook-waiting/1")

    toast, announcement = telegram_buttons.handle(callback(email_id, verdict="show"))

    assert toast == "Draft below"
    assert announcement is None
    text, keyboard = posted[0]
    assert "Sending it today" in text
    assert [b["callback_data"] for row in keyboard for b in row] == [
        f"v:send:{email_id}",
        f"v:draft:{email_id}",
        f"v:skip:{email_id}",
    ]


def test_plain_text_is_not_a_command():
    assert telegram_buttons.apply_command("just a message") is None


def test_an_unknown_command_says_so(client, monkeypatch):
    posted = []
    monkeypatch.setattr(
        telegram_buttons.notify, "send", lambda text, keyboard=None: bool(posted.append(text)) or True
    )

    note = telegram_buttons.apply_command("/delete 12")

    assert note == "unknown /delete"
    assert "/help" in posted[0]


def test_help_lists_the_commands(client, monkeypatch):
    posted = []
    monkeypatch.setattr(
        telegram_buttons.notify, "send", lambda text, keyboard=None: bool(posted.append(text)) or True
    )

    telegram_buttons.apply_command("/help")

    for command in ("/list", "/show", "/edit", "/add", "/digest", "/status"):
        assert command in posted[0]


def test_status_reports_the_counts_and_the_posture(client, seed_email, monkeypatch):
    posted = []
    monkeypatch.setattr(
        telegram_buttons.notify, "send", lambda text, keyboard=None: bool(posted.append(text)) or True
    )
    seed_email()

    telegram_buttons.apply_command("/status")

    assert "Triage service is up" in posted[0]
    assert "sending on its own: off" in posted[0]


def test_list_shows_what_is_waiting_now_with_buttons(client, seed_email, monkeypatch):
    posted = []
    monkeypatch.setattr(
        telegram_buttons.notify,
        "send",
        lambda text, keyboard=None: bool(posted.append((text, keyboard))) or True,
    )
    email_id = _pending_with_draft(seed_email)

    note = telegram_buttons.apply_command("/list")

    assert note == "listed 1"
    text, keyboard = posted[0]
    assert "1 waiting right now" in text
    assert keyboard[0][0]["callback_data"] == f"v:show:{email_id}"


def test_list_says_so_when_the_queue_is_empty(client, monkeypatch):
    posted = []
    monkeypatch.setattr(
        telegram_buttons.notify, "send", lambda text, keyboard=None: bool(posted.append(text)) or True
    )

    assert telegram_buttons.apply_command("/list") == "nothing waiting"
    assert "Nothing is waiting" in posted[0]


def test_show_needs_a_number(client, monkeypatch):
    posted = []
    monkeypatch.setattr(
        telegram_buttons.notify, "send", lambda text, keyboard=None: bool(posted.append(text)) or True
    )

    assert telegram_buttons.apply_command("/show later") == "show: bad id"
    assert "Use /show" in posted[0]


def test_show_posts_the_draft_for_one_message(client, seed_email, monkeypatch):
    posted = []
    monkeypatch.setattr(
        telegram_buttons.notify,
        "send",
        lambda text, keyboard=None: bool(posted.append(text)) or True,
    )
    email_id = _pending_with_draft(seed_email)

    assert telegram_buttons.apply_command(f"/show {email_id}") == f"showed {email_id}"
    assert "Sending it today" in posted[0]


def test_edit_replaces_the_draft_and_shows_it_again(client, seed_email, monkeypatch):
    posted = []
    monkeypatch.setattr(
        telegram_buttons.notify,
        "send",
        lambda text, keyboard=None: bool(posted.append(text)) or True,
    )
    email_id = _pending_with_draft(seed_email)

    note = telegram_buttons.apply_command(f"/edit {email_id} Completely rewritten.")

    assert note == f"Draft {email_id} updated"
    assert emails.get(email_id)["draft_reply"] == "Completely rewritten."
    assert "Completely rewritten" in posted[0]


def test_add_appends_to_the_draft(client, seed_email, monkeypatch):
    monkeypatch.setattr(telegram_buttons.notify, "send", lambda text, keyboard=None: True)
    email_id = _pending_with_draft(seed_email)

    telegram_buttons.apply_command(f"/add {email_id} One more thing.")

    assert emails.get(email_id)["draft_reply"] == "Sending it today.\n\nOne more thing."


def test_editing_something_already_decided_is_refused(client, seed_email, monkeypatch):
    monkeypatch.setattr(telegram_buttons.notify, "send", lambda text, keyboard=None: True)
    email_id = seed_email()

    note = telegram_buttons.apply_command(f"/edit {email_id} nope")

    assert "not awaiting review" in note


def _pending_with_draft(seed_email):
    email_id = seed_email()
    emails.save_analysis(
        email_id,
        summary="s",
        category="client",
        needs_reply=True,
        urgency="today",
        proposed_action="reply",
        draft_reply="Sending it today.",
        confidence=0.9,
        reasoning="r",
    )
    emails.mark_awaiting(email_id, "http://n8n:5678/webhook-waiting/1")
    return email_id


def test_a_decided_draft_is_rewritten_into_its_outcome(client, seed_email, monkeypatch, tapped):
    """No receipt message: the draft itself becomes the record of what happened."""
    monkeypatch.setattr(
        "service.verdict.httpx.post", lambda url, json=None, timeout=None: _ok()
    )
    email_id = _pending_with_draft(seed_email)
    keyboard = telegram_buttons.decision_keyboard({"id": email_id, "draft_reply": "x"})

    toast, announcement = telegram_buttons.handle(
        callback(email_id, verdict="draft", keyboard=keyboard)
    )

    assert announcement is None
    assert "Drafts folder" in toast
    assert "March invoice" in tapped["edits"][0]


def test_a_tap_from_a_list_only_loses_its_button(client, seed_email, monkeypatch, tapped):
    """A list covers several messages, so it is trimmed rather than rewritten."""
    monkeypatch.setattr(
        "service.verdict.httpx.post", lambda url, json=None, timeout=None: _ok()
    )
    email_id = _pending_with_draft(seed_email)
    listing = [
        [{"text": "1", "callback_data": f"v:skip:{email_id}"}],
        [{"text": "2", "callback_data": "v:skip:999"}],
    ]

    toast, announcement = telegram_buttons.handle(
        callback(email_id, verdict="skip", keyboard=listing)
    )

    assert announcement is None
    assert tapped["edits"] == []
    assert tapped["keyboards"][0] == [listing[1]]


def test_the_poll_waits_for_telegram_instead_of_returning_empty(client, monkeypatch):
    """Long polling is what makes a tap feel instant."""
    from service.config import get_settings

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "-100")
    get_settings.cache_clear()
    seen = {}

    def fake_updates(offset, limit=50, wait=0):
        seen["wait"] = wait
        return []

    monkeypatch.setattr(telegram_buttons.notify, "get_updates", fake_updates)

    telegram_buttons.poll()

    assert seen["wait"] == telegram_buttons.POLL_WAIT_SECONDS
