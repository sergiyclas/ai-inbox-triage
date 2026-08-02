"""Reading the mailbox over IMAP.

The poller never touches message flags. It remembers the highest UID it has
already seen and asks for everything above it, so running this against a real
inbox does not mark anything as read.
"""

from __future__ import annotations

import imaplib
import logging
from collections.abc import Iterator
from contextlib import contextmanager

from service.config import get_settings
from service.mail.message import InboundEmail, parse

logger = logging.getLogger(__name__)

FETCH_LIMIT = 50


class MailboxError(RuntimeError):
    """The mailbox could not be reached or answered unexpectedly."""


@contextmanager
def connect() -> Iterator[imaplib.IMAP4]:
    settings = get_settings()
    if not settings.imap_host:
        raise MailboxError("IMAP_HOST is not set")

    factory = imaplib.IMAP4_SSL if settings.imap_ssl else imaplib.IMAP4
    try:
        client = factory(settings.imap_host, settings.imap_port)
    except OSError as exc:
        raise MailboxError(f"cannot reach {settings.imap_host}: {exc}") from exc

    try:
        client.login(settings.imap_user, settings.imap_password)
        yield client
    except imaplib.IMAP4.error as exc:
        raise MailboxError(f"IMAP error: {exc}") from exc
    finally:
        try:
            client.logout()
        except (imaplib.IMAP4.error, OSError):
            pass


def _uids_above(client: imaplib.IMAP4, last_uid: int) -> list[int]:
    """UIDs newer than the watermark.

    `UID n:*` always returns at least the newest message even when its UID is
    below n, so the result still has to be filtered.
    """
    status, data = client.uid("SEARCH", None, f"UID {last_uid + 1}:*")
    if status != "OK":
        raise MailboxError(f"SEARCH failed: {status}")
    raw = data[0] or b""
    return sorted(uid for uid in (int(part) for part in raw.split()) if uid > last_uid)


def fetch_new(last_uid: int, limit: int = FETCH_LIMIT) -> list[tuple[int, InboundEmail]]:
    """Return (uid, email) for messages above the watermark, oldest first."""
    settings = get_settings()
    collected: list[tuple[int, InboundEmail]] = []

    with connect() as client:
        status, _ = client.select(settings.imap_folder, readonly=True)
        if status != "OK":
            raise MailboxError(f"cannot open folder {settings.imap_folder!r}")

        for uid in _uids_above(client, last_uid)[:limit]:
            status, data = client.uid("FETCH", str(uid), "(BODY.PEEK[])")
            if status != "OK" or not data or not isinstance(data[0], tuple):
                logger.warning("Skipping UID %s: unexpected FETCH response", uid)
                continue
            collected.append((uid, parse(data[0][1], settings.mailbox_address)))

    return collected
