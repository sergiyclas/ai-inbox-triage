"""What Telegram can do with a waiting message.

Nothing is sent from the digest itself: it only offers to show a draft. The
decisions live under the draft, next to the text they would send, because
approving a letter you cannot read is the thing this project exists to avoid.

The text can be rewritten from the phone too - `/edit` replaces a draft,
`/add` appends to it - and the updated draft comes back with its buttons.

Telegram cannot push anything to a service with no public HTTPS endpoint, so the
service pulls: the n8n scheduler calls `POST /telegram/poll` and every tap and
command since the last call is applied.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

from service import notify
from service.config import get_settings
from service.storage import emails, state
from service.verdict import VerdictError, apply

logger = logging.getLogger(__name__)

OFFSET_KEY = "telegram_update_offset"
#: Buttons get unreadable past a handful of messages; the rest are a link away.
MAX_BUTTON_ROWS = 5
DRAFT_LIMIT = 2500

LABELS = {"send": "✅ Send as is", "draft": "📄 Save to Drafts", "skip": "✕ Nothing to send"}
DONE = {
    "send": "Sent to {who}",
    "draft": "Waiting in your Drafts folder",
    "skip": "Filed, nothing sent",
}


def is_public_url(url: str) -> bool:
    """Telegram refuses a URL button that nobody on the internet could open.

    A localhost address or a bare container name is a 400 from the API, so those
    buttons are left out rather than losing the whole message.
    """
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host:
        return False
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
        return False
    return "." in host and not host.startswith(("10.", "192.168.", "172.16."))


def _short_name(email: dict[str, Any]) -> str:
    who = email.get("sender_name") or email.get("sender") or "unknown"
    return who.split()[0][:18]


def build_keyboard(waiting: list[dict[str, Any]], review_url: str, inbox_url: str) -> notify.Keyboard:
    """The digest offers to *show* a draft. It never offers to send one."""
    keyboard: notify.Keyboard = []
    row: list[dict[str, Any]] = []
    for email in waiting[:MAX_BUTTON_ROWS]:
        row.append(
            {
                "text": f"👁 {_short_name(email)}",
                "callback_data": f"v:show:{email['id']}",
            }
        )
        if len(row) == 2:
            keyboard.append(row)
            row = []
    if row:
        keyboard.append(row)

    footer = [
        {"text": f"📥 Review queue ({len(waiting)})", "url": review_url},
        {"text": "📊 Mailbox", "url": inbox_url},
    ]
    reachable = [button for button in footer if is_public_url(button["url"])]
    if reachable:
        keyboard.append(reachable)
    elif review_url:
        logger.info(
            "PUBLIC_URL %r is not reachable from Telegram, omitting the link buttons", review_url
        )
    return keyboard


def decision_keyboard(email: dict[str, Any]) -> notify.Keyboard:
    """The buttons that sit under a draft, where the text is visible."""
    email_id = email["id"]
    if not email.get("draft_reply"):
        return [[{"text": LABELS["skip"], "callback_data": f"v:skip:{email_id}"}]]
    return [
        [
            {"text": LABELS["send"], "callback_data": f"v:send:{email_id}"},
            {"text": LABELS["draft"], "callback_data": f"v:draft:{email_id}"},
        ],
        [{"text": LABELS["skip"], "callback_data": f"v:skip:{email_id}"}],
    ]


def render_draft(email: dict[str, Any]) -> str:
    """The full reply, plus how to change it without leaving the chat."""
    email_id = email["id"]
    who = email.get("sender_name") or email.get("sender") or "unknown"
    draft = (email.get("draft_reply") or "").strip()
    lines = [
        f"✉️ *Reply to {notify.escape(who)}*",
        f"_{notify.escape(email.get('subject') or '')}_",
        "",
    ]
    if draft:
        lines.append(notify.escape(draft[:DRAFT_LIMIT]))
        if len(draft) > DRAFT_LIMIT:
            lines.append(notify.escape("…(truncated, open the queue for the rest)"))
        lines += [
            "",
            notify.escape(f"/edit {email_id} <text> replaces this"),
            notify.escape(f"/add {email_id} <text> appends to it"),
        ]
    else:
        lines.append(notify.escape("No draft: the model could not answer this one on its own."))
    return "\n".join(lines)


def show_draft(email_id: int) -> str:
    email = emails.get(email_id)
    if email is None:
        return "That message is gone"
    if email["status"] != emails.STATUS_PENDING:
        return "Already decided"
    notify.send(render_draft(email), decision_keyboard(email))
    return "Draft below"


def strip_row(keyboard: notify.Keyboard, email_id: int) -> notify.Keyboard:
    """Drop the buttons belonging to a message that has just been decided."""
    marker = f":{email_id}"
    trimmed = []
    for row in keyboard:
        kept = [
            button
            for button in row
            if not str(button.get("callback_data", "")).endswith(marker)
        ]
        if kept:
            trimmed.append(kept)
    return trimmed


def parse(callback_data: str) -> tuple[str, int] | None:
    parts = callback_data.split(":")
    if len(parts) != 3 or parts[0] != "v":
        return None
    try:
        return parts[1], int(parts[2])
    except ValueError:
        return None


def parse_command(text: str) -> tuple[str, int, str] | None:
    """`/edit 12 some text` or `/add 12 some text`."""
    parts = (text or "").strip().split(maxsplit=2)
    if len(parts) < 3:
        return None
    command = parts[0].lstrip("/").split("@")[0].lower()
    if command not in ("edit", "add"):
        return None
    try:
        return command, int(parts[1]), parts[2].strip()
    except ValueError:
        return None


def apply_command(text: str) -> str | None:
    """Rewrite a draft from the chat. Returns a note, or None if not a command."""
    parsed = parse_command(text)
    if parsed is None:
        return None

    command, email_id, addition = parsed
    email = emails.get(email_id)
    if email is None:
        return f"No message {email_id}"
    if email["status"] != emails.STATUS_PENDING:
        return f"Message {email_id} is not awaiting review"

    current = (email.get("draft_reply") or "").strip()
    updated = addition if command == "edit" else (f"{current}\n\n{addition}" if current else addition)
    emails.update_draft(email_id, updated)

    refreshed = emails.get(email_id) or {}
    notify.send(render_draft(refreshed), decision_keyboard(refreshed))
    return f"Draft {email_id} updated"


def _who(email_id: int) -> str:
    email = emails.get(email_id) or {}
    return email.get("sender_name") or email.get("sender") or "the sender"


def handle(callback: dict[str, Any]) -> str:
    """Apply one tap. Returns the toast shown on the reviewer's phone."""
    parsed = parse(callback.get("data") or "")
    if parsed is None:
        return "Sorry, that button is no longer valid"

    verdict, email_id = parsed
    if verdict == "show":
        return show_draft(email_id)

    who = _who(email_id)
    try:
        apply(email_id, verdict)
    except VerdictError as exc:
        logger.info("Tap on email %s rejected: %s", email_id, exc)
        return str(exc)

    message = callback.get("message") or {}
    keyboard = (message.get("reply_markup") or {}).get("inline_keyboard")
    if keyboard and message.get("message_id"):
        notify.replace_keyboard(message["message_id"], strip_row(keyboard, email_id))

    return DONE[verdict].format(who=who)


def poll() -> dict[str, Any]:
    """Apply every tap and command since the last call."""
    if not get_settings().telegram_enabled:
        return {"handled": 0, "reason": "telegram not configured"}

    offset = int(state.get(OFFSET_KEY, "0") or 0)
    updates = notify.get_updates(offset)
    handled = []

    for update in updates:
        offset = max(offset, int(update.get("update_id", 0)) + 1)
        callback = update.get("callback_query")
        if callback:
            toast = handle(callback)
            notify.acknowledge(callback.get("id", ""), toast)
            handled.append(toast)
            continue
        posted = update.get("channel_post") or update.get("message") or {}
        note = apply_command(posted.get("text") or "")
        if note:
            handled.append(note)

    if updates:
        state.set(OFFSET_KEY, str(offset))
    return {"handled": len(handled), "results": handled}
