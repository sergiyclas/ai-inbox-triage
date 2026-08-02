"""Getting a reply out of the service: as a draft, or actually sent.

Saving a draft only ever adds a message to the Drafts folder, so it is on by
default. Sending and archiving change something the owner would notice, so both
are switched off until asked for.
"""

from __future__ import annotations

import imaplib
import logging
import smtplib
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Any

from service.config import get_settings
from service.mail.imap import MailboxError, connect

logger = logging.getLogger(__name__)

SMTP_TIMEOUT = 20


def build_reply(email: dict[str, Any], body: str) -> EmailMessage:
    """A reply that mail clients will thread under the original message."""
    settings = get_settings()
    reply = EmailMessage()
    reply["From"] = settings.mailbox_address
    reply["To"] = email["sender"]
    subject = email.get("subject") or ""
    reply["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    reply["Date"] = formatdate(localtime=True)
    reply["Message-ID"] = make_msgid()

    original_id = email.get("message_id")
    if original_id:
        reply["In-Reply-To"] = original_id
        thread_key = email.get("thread_key")
        references = [ref for ref in (thread_key, original_id) if ref]
        reply["References"] = " ".join(dict.fromkeys(references))

    signature = settings.mail_signature
    reply.set_content(f"{body}\n\n{signature}" if signature else body)
    return reply


def save_draft(email: dict[str, Any], body: str) -> None:
    """Append the reply to the Drafts folder so the owner can send it by hand."""
    settings = get_settings()
    folder = settings.imap_drafts_folder
    raw = build_reply(email, body).as_bytes()

    with connect() as client:
        status, detail = _append(client, folder, raw)
        if status != "OK":
            # A server that has no Drafts folder answers [TRYCREATE], which is
            # IMAP for "make it and try again". Gmail names it differently, so
            # this also covers a mistyped IMAP_DRAFTS_FOLDER.
            logger.info("Creating the %r folder and retrying the draft", folder)
            client.create(folder)
            client.subscribe(folder)
            status, detail = _append(client, folder, raw)

    if status != "OK":
        raise MailboxError(f"could not save the draft: {detail}")
    logger.info("Draft saved for email %s", email.get("id"))


def _append(client, folder: str, raw: bytes):
    try:
        return client.append(folder, "\\Draft", imaplib.Time2Internaldate(time.time()), raw)
    except imaplib.IMAP4.error as exc:
        return "NO", str(exc)


def send(email: dict[str, Any], body: str) -> None:
    """Actually send the reply over SMTP."""
    settings = get_settings()
    if not settings.smtp_enabled:
        raise MailboxError("SMTP is not configured")

    message = build_reply(email, body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT) as server:
            if settings.smtp_starttls:
                server.starttls()
            if settings.smtp_user:
                server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        raise MailboxError(f"could not send the reply: {exc}") from exc
    logger.info("Reply sent for email %s to %s", email.get("id"), email.get("sender"))


def archive(email: dict[str, Any]) -> bool:
    """Move the message out of the inbox. Returns whether anything was moved."""
    settings = get_settings()
    uid = email.get("uid")
    if not settings.archive_enabled:
        logger.info("Archiving is switched off, leaving email %s where it is", email.get("id"))
        return False
    if not uid:
        logger.warning("Email %s has no UID, cannot archive it", email.get("id"))
        return False

    with connect() as client:
        status, _ = client.select(settings.imap_folder)
        if status != "OK":
            raise MailboxError(f"cannot open folder {settings.imap_folder!r}")
        status, detail = client.uid("COPY", str(uid), settings.imap_archive_folder)
        if status != "OK":
            raise MailboxError(f"could not copy to the archive: {detail}")
        client.uid("STORE", str(uid), "+FLAGS", "(\\Deleted)")
        client.expunge()
    logger.info("Archived email %s", email.get("id"))
    return True
