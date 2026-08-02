"""What Telegram can do with a waiting message.

Nothing is sent from the digest itself: it only offers to show a draft. The
decisions live under the draft, next to the text they would send, because
approving a letter you cannot read is the thing this project exists to avoid.

Everything the reviewer needs to know is said as a message, never only as a
toast: a channel does not show toasts, so a silent tap looks like a dead bot.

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
SUMMARY_LIMIT = 110
#: Long-poll window. Telegram answers the moment a tap arrives; the schedule
#: only has to re-open the connection afterwards.
POLL_WAIT_SECONDS = 20

LABELS = {"send": "✅ Send as is", "draft": "📄 Save to Drafts", "skip": "✕ Nothing to send"}
DONE = {
    "send": "Sent to {who}",
    "draft": "Draft for {who} is waiting in your Drafts folder",
    "skip": "Filed, nothing sent to {who}",
}
ICONS = {"send": "✅", "draft": "📄", "skip": "✕"}

HELP_LINES = [
    "*What I understand*",
    "/list - what is waiting right now, with buttons",
    "/show 3 - the full draft for one message",
    "/edit 3 your text - replace that draft",
    "/add 3 your text - append to it",
    "/digest - send the summary now",
    "/status - whether I am up, and how I am configured",
]

COMMANDS = [
    {"command": "list", "description": "What is waiting right now"},
    {"command": "status", "description": "Is the service up, and how it is set"},
    {"command": "digest", "description": "Send the summary now"},
    {"command": "show", "description": "Show the draft for one message"},
    {"command": "edit", "description": "Replace a draft"},
    {"command": "add", "description": "Append to a draft"},
    {"command": "help", "description": "List the commands"},
]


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


def _who(email: dict[str, Any] | None) -> str:
    email = email or {}
    return email.get("sender_name") or email.get("sender") or "the sender"


def _short_name(email: dict[str, Any]) -> str:
    return _who(email).split()[0][:18]


def _shorten(text: str, limit: int = SUMMARY_LIMIT) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def build_keyboard(waiting: list[dict[str, Any]], review_url: str, inbox_url: str) -> notify.Keyboard:
    """The digest offers to *show* a draft. It never offers to send one."""
    keyboard: notify.Keyboard = []
    row: list[dict[str, Any]] = []
    for email in waiting[:MAX_BUTTON_ROWS]:
        row.append({"text": f"👁 {_short_name(email)}", "callback_data": f"v:show:{email['id']}"})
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
    draft = (email.get("draft_reply") or "").strip()
    lines = [
        f"✉️ *Reply to {notify.escape(_who(email))}*",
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


def strip_row(keyboard: notify.Keyboard, email_id: int) -> notify.Keyboard:
    """Drop the buttons belonging to a message that has just been decided."""
    marker = f":{email_id}"
    trimmed = []
    for row in keyboard:
        kept = [
            button for button in row if not str(button.get("callback_data", "")).endswith(marker)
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


def outcome_line(email: dict[str, Any], verdict: str) -> str:
    """What the decided message turns into: one line, no buttons."""
    subject = _shorten(email.get("subject") or "", 60)
    return (
        f"{ICONS[verdict]} *{notify.escape(DONE[verdict].format(who=_who(email)))}*\n"
        f"_{notify.escape(subject)}_"
    )


def handle(callback: dict[str, Any]) -> tuple[str, str | None]:
    """Apply one tap.

    Returns the toast for the tapping device and, when the chat still needs to
    be told something, a line to post. The normal path posts nothing: the
    message that was decided is rewritten into its own outcome, so the chat does
    not grow a receipt for every button.
    """
    parsed = parse(callback.get("data") or "")
    if parsed is None:
        return "That button is no longer valid", "⚠️ That button belongs to an older message"

    verdict, email_id = parsed
    email = emails.get(email_id)
    who = _who(email)

    if verdict == "show":
        if email is None:
            return "Gone", f"⚠️ Message {email_id} is gone"
        if email["status"] != emails.STATUS_PENDING:
            message = callback.get("message") or {}
            keyboard = (message.get("reply_markup") or {}).get("inline_keyboard") or []
            if message.get("message_id") and keyboard:
                notify.replace_keyboard(
                    message["message_id"], strip_row(keyboard, email_id)
                )
                return "Already handled", None
            return "Already handled", f"✔️ {who} was already handled, nothing waiting"
        notify.send(render_draft(email), decision_keyboard(email))
        return "Draft below", None

    try:
        apply(email_id, verdict)
    except VerdictError as exc:
        logger.info("Tap on email %s rejected: %s", email_id, exc)
        return str(exc), f"⚠️ {who}: {exc}"

    done = DONE[verdict].format(who=who)
    message = callback.get("message") or {}
    message_id = message.get("message_id")
    keyboard = (message.get("reply_markup") or {}).get("inline_keyboard") or []

    if message_id and _is_draft_message(keyboard, email_id):
        # The tap came from the draft itself: replace it with what happened.
        if notify.edit_message(message_id, outcome_line(email or {}, verdict)):
            return done, None
    elif message_id and keyboard:
        # The tap came from a list: just drop that entry from the buttons.
        notify.replace_keyboard(message_id, strip_row(keyboard, email_id))
        return done, None

    return done, f"{ICONS[verdict]} {done}"


def _is_draft_message(keyboard: notify.Keyboard, email_id: int) -> bool:
    """A draft message carries only that message's own decisions."""
    data = [
        str(button.get("callback_data", "")) for row in keyboard for button in row
    ]
    return bool(data) and all(item.endswith(f":{email_id}") for item in data)


def status_text() -> str:
    from service import policy

    settings = get_settings()
    counts = emails.counts_by_status()
    lines = [
        "🟢 *Triage service is up*",
        notify.escape(f"waiting for you: {counts.get(emails.STATUS_PENDING, 0)}"),
        notify.escape(f"handled: {counts.get(emails.STATUS_DONE, 0)}"),
        notify.escape(f"filed from headers: {counts.get(emails.STATUS_SKIPPED, 0)}"),
        "",
        notify.escape(f"mailbox: {'connected' if settings.mailbox_enabled else 'not configured'}"),
        notify.escape(
            f"sending on its own: {'on' if policy.load()['auto_send_enabled'] else 'off'}"
        ),
        notify.escape(f"archiving: {'on' if settings.archive_enabled else 'off'}"),
    ]
    return "\n".join(lines)


def list_waiting() -> str:
    waiting = emails.list_by_status(emails.STATUS_PENDING)
    if not waiting:
        notify.send("📭 " + notify.escape("Nothing is waiting for you right now."))
        return "nothing waiting"

    lines = [f"📥 *{len(waiting)} waiting right now*", ""]
    for position, email in enumerate(waiting[:MAX_BUTTON_ROWS], start=1):
        summary = _shorten(email.get("summary") or email.get("subject") or "")
        lines.append(f"{position}\\. *{notify.escape(_who(email))}* – {notify.escape(summary)}")
    if len(waiting) > MAX_BUTTON_ROWS:
        lines.append(notify.escape(f"…and {len(waiting) - MAX_BUTTON_ROWS} more in the queue"))

    public = get_settings().public_url
    notify.send("\n".join(lines), build_keyboard(waiting, f"{public}/review", f"{public}/inbox"))
    return f"listed {len(waiting)}"


def rewrite_draft(command: str, rest: str) -> str:
    parts = rest.strip().split(maxsplit=1)
    if len(parts) < 2 or not parts[0].isdigit():
        notify.send(notify.escape(f"Use /{command} <id> <text>"))
        return f"{command}: bad arguments"

    email_id = int(parts[0])
    email = emails.get(email_id)
    if email is None:
        notify.send(notify.escape(f"No message {email_id}"))
        return f"{command}: unknown"
    if email["status"] != emails.STATUS_PENDING:
        notify.send(notify.escape(f"Message {email_id} is not awaiting review"))
        return f"{command}: not awaiting review"

    current = (email.get("draft_reply") or "").strip()
    addition = parts[1].strip()
    updated = (
        addition if command == "edit" else (f"{current}\n\n{addition}" if current else addition)
    )
    emails.update_draft(email_id, updated)

    refreshed = emails.get(email_id) or {}
    notify.send(render_draft(refreshed), decision_keyboard(refreshed))
    return f"Draft {email_id} updated"


def apply_command(text: str) -> str | None:
    """Handle a chat command. Returns a note, or None if it was not one."""
    stripped = (text or "").strip()
    if not stripped.startswith("/"):
        return None

    word, _, rest = stripped.partition(" ")
    command = word.lstrip("/").split("@")[0].lower()

    if command == "help":
        notify.send("\n".join([HELP_LINES[0], *(notify.escape(line) for line in HELP_LINES[1:])]))
        return "help"
    if command == "status":
        notify.send(status_text())
        return "status"
    if command == "list":
        return list_waiting()
    if command == "digest":
        from service import digest

        public = get_settings().public_url
        result = digest.send(f"{public}/review", skip_when_empty=False)
        return f"digest sent={result['sent']}"
    if command == "show":
        argument = rest.strip().split(" ")[0] if rest.strip() else ""
        if not argument.isdigit():
            notify.send(notify.escape("Use /show <id>, for example /show 3"))
            return "show: bad id"
        email = emails.get(int(argument))
        if email is None:
            notify.send(notify.escape(f"No message {argument}"))
            return "show: unknown"
        notify.send(render_draft(email), decision_keyboard(email))
        return f"showed {argument}"
    if command in ("edit", "add"):
        return rewrite_draft(command, rest)

    notify.send(notify.escape(f"I do not know /{command}. Try /help"))
    return f"unknown /{command}"


def register_commands() -> None:
    """Offer the command list to Telegram clients. Best effort."""
    notify.set_commands(COMMANDS)


def poll() -> dict[str, Any]:
    """Apply every tap and command since the last call."""
    if not get_settings().telegram_enabled:
        return {"handled": 0, "reason": "telegram not configured"}

    offset = int(state.get(OFFSET_KEY, "0") or 0)
    updates = notify.get_updates(offset, wait=POLL_WAIT_SECONDS)
    handled = []

    for update in updates:
        offset = max(offset, int(update.get("update_id", 0)) + 1)
        callback = update.get("callback_query")
        if callback:
            toast, announcement = handle(callback)
            notify.acknowledge(callback.get("id", ""), toast)
            if announcement:
                # A toast is invisible on a channel post, so say it out loud.
                notify.send(notify.escape(announcement))
            handled.append(toast)
            continue
        posted = update.get("channel_post") or update.get("message") or {}
        note = apply_command(posted.get("text") or "")
        if note:
            handled.append(note)

    if updates:
        state.set(OFFSET_KEY, str(offset))
    if handled:
        logger.info("Telegram: applied %s", "; ".join(handled))
    return {"handled": len(handled), "results": handled}
