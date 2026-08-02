"""Parse an RFC 822 message into the shape the rest of the service works with.

Everything here is deterministic and runs before the model is involved, so the
cheap decisions (a newsletter is a newsletter) never cost a token.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from email import message_from_bytes, utils
from email.header import decode_header, make_header
from email.message import Message
from html.parser import HTMLParser

MAX_BODY_CHARS = 6000

# Local parts that never read a reply. Answering them is at best pointless and
# at worst an auto-responder loop.
NO_REPLY_LOCAL_PARTS = (
    "noreply",
    "no-reply",
    "no_reply",
    "donotreply",
    "do-not-reply",
    "mailer-daemon",
    "postmaster",
    "bounce",
    "bounces",
)

BULK_PRECEDENCE = ("bulk", "list", "junk")

#: Set when the message is a mass mailing: it is archived without being analysed.
PREFILTER_BULK = "bulk"
#: A machine wrote it. Worth summarising, never worth replying to.
PREFILTER_AUTOMATED = "automated"
#: The sender address cannot receive replies.
PREFILTER_NO_REPLY = "no_reply_address"
#: We sent it ourselves; ignore it completely.
PREFILTER_SELF = "self"

SKIP_ENTIRELY = (PREFILTER_BULK, PREFILTER_SELF)
NEVER_REPLY = (PREFILTER_BULK, PREFILTER_AUTOMATED, PREFILTER_NO_REPLY, PREFILTER_SELF)


@dataclass(frozen=True)
class InboundEmail:
    message_id: str
    thread_key: str
    sender: str
    sender_name: str
    recipients: str
    subject: str
    body: str
    received_at: str
    prefilter: str | None

    @property
    def needs_analysis(self) -> bool:
        return self.prefilter not in SKIP_ENTIRELY

    @property
    def can_reply(self) -> bool:
        return self.prefilter not in NEVER_REPLY


class _TextExtractor(HTMLParser):
    """Turn an HTML part into readable text without pulling in a dependency."""

    _SKIP = {"script", "style", "head"}
    _BREAK = {"p", "br", "div", "tr", "li", "h1", "h2", "h3", "h4"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []
        self._depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._depth += 1
        elif tag in self._BREAK:
            self._chunks.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._depth:
            self._depth -= 1

    def handle_data(self, data):
        if not self._depth:
            self._chunks.append(data)

    def text(self) -> str:
        return "".join(self._chunks)


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    return collapse(parser.text())


def collapse(text: str) -> str:
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return "\n".join(line.strip() for line in text.split("\n")).strip()


def decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value))).strip()
    except (UnicodeDecodeError, LookupError, ValueError):
        return value.strip()


def _payload_text(part: Message) -> str:
    payload = part.get_payload(decode=True)
    if payload is None:
        return ""
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, errors="replace")
    except LookupError:
        return payload.decode("utf-8", errors="replace")


def extract_body(message: Message) -> str:
    """Prefer text/plain, fall back to the HTML part rendered as text."""
    plain: list[str] = []
    html: list[str] = []

    for part in message.walk():
        if part.get_content_maintype() == "multipart":
            continue
        if part.get_content_disposition() == "attachment":
            continue
        content_type = part.get_content_type()
        if content_type == "text/plain":
            plain.append(_payload_text(part))
        elif content_type == "text/html":
            html.append(_payload_text(part))

    # A multipart/alternative often carries an empty text/plain part next to the
    # real HTML one, so blank parts must not win over the HTML.
    plain = [part for part in plain if part.strip()]
    html = [part for part in html if part.strip()]

    if plain:
        return collapse("\n".join(plain))
    if html:
        return html_to_text("\n".join(html))
    return ""


def truncate(body: str, limit: int = MAX_BODY_CHARS) -> str:
    if len(body) <= limit:
        return body
    return body[:limit].rstrip() + "\n[truncated]"


def _received_at(message: Message) -> str:
    raw = message.get("Date")
    if raw:
        try:
            parsed = utils.parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            parsed = None
        if parsed is not None:
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _thread_key(message: Message, message_id: str) -> str:
    references = (message.get("References") or "").split()
    if references:
        return references[0]
    in_reply_to = (message.get("In-Reply-To") or "").strip()
    return in_reply_to or message_id


def classify_transport(message: Message, sender: str, own_address: str) -> str | None:
    """Decide, from the headers alone, how much attention the message deserves."""
    if own_address and sender.lower() == own_address.lower():
        return PREFILTER_SELF
    if message.get("List-Unsubscribe") or message.get("List-Id"):
        return PREFILTER_BULK
    precedence = (message.get("Precedence") or "").strip().lower()
    if precedence in BULK_PRECEDENCE:
        return PREFILTER_BULK
    auto_submitted = (message.get("Auto-Submitted") or "").strip().lower()
    if auto_submitted and auto_submitted != "no":
        return PREFILTER_AUTOMATED
    local_part = sender.split("@", 1)[0].lower()
    if local_part in NO_REPLY_LOCAL_PARTS:
        return PREFILTER_NO_REPLY
    return None


def parse(raw: bytes, own_address: str = "") -> InboundEmail:
    message = message_from_bytes(raw)
    sender_name, sender = utils.parseaddr(decode(message.get("From")))
    recipients = ", ".join(
        address
        for _, address in utils.getaddresses(
            [decode(message.get("To")), decode(message.get("Cc"))]
        )
        if address
    )
    message_id = (message.get("Message-ID") or "").strip() or utils.make_msgid()

    return InboundEmail(
        message_id=message_id,
        thread_key=_thread_key(message, message_id),
        sender=sender,
        sender_name=sender_name,
        recipients=recipients,
        subject=decode(message.get("Subject")) or "(no subject)",
        body=truncate(extract_body(message)),
        received_at=_received_at(message),
        prefilter=classify_transport(message, sender, own_address),
    )
