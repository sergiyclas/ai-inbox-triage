"""Storage for the mailbox: one row per message, plus the IMAP read watermark."""

from __future__ import annotations

from typing import Any

from service.mail.message import InboundEmail
from service.storage.connection import connect, now

SCHEMA = """
CREATE TABLE IF NOT EXISTS emails (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id       TEXT    NOT NULL UNIQUE,
    thread_key       TEXT    NOT NULL,
    uid              INTEGER,
    sender           TEXT    NOT NULL,
    sender_name      TEXT    NOT NULL DEFAULT '',
    recipients       TEXT    NOT NULL DEFAULT '',
    subject          TEXT    NOT NULL,
    body             TEXT    NOT NULL,
    received_at      TEXT    NOT NULL,
    prefilter        TEXT,

    summary          TEXT,
    category         TEXT,
    needs_reply      INTEGER,
    urgency          TEXT,
    proposed_action  TEXT,
    draft_reply      TEXT,
    confidence       REAL,
    reasoning        TEXT,

    decision         TEXT,
    decision_reason  TEXT,
    resume_url       TEXT,

    final_action     TEXT,
    final_reply      TEXT,
    resolved_by      TEXT,
    resolved_at      TEXT,
    digest_sent_at   TEXT,

    status           TEXT    NOT NULL,
    ingested_at      TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS emails_status ON emails (status);
CREATE INDEX IF NOT EXISTS emails_thread ON emails (thread_key);

CREATE TABLE IF NOT EXISTS mailbox_state (
    folder    TEXT PRIMARY KEY,
    last_uid  INTEGER NOT NULL,
    polled_at TEXT    NOT NULL
);
"""

#: Straight from the mailbox, nothing decided yet.
STATUS_INGESTED = "ingested"
#: The headers alone were enough; the model was never called.
STATUS_SKIPPED = "skipped"
#: The model has read it and a decision is recorded.
STATUS_ANALYZED = "analyzed"
#: Parked, waiting for a person.
STATUS_PENDING = "pending"
#: The action was carried out.
STATUS_DONE = "done"


def init_db() -> None:
    with connect() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)


def get_last_uid(folder: str) -> int:
    with connect() as conn:
        row = conn.execute(
            "SELECT last_uid FROM mailbox_state WHERE folder = ?", (folder,)
        ).fetchone()
        return int(row["last_uid"]) if row else 0


def set_last_uid(folder: str, last_uid: int) -> None:
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO mailbox_state (folder, last_uid, polled_at) VALUES (?, ?, ?)
            ON CONFLICT (folder) DO UPDATE SET last_uid = excluded.last_uid,
                                               polled_at = excluded.polled_at
            """,
            (folder, last_uid, now()),
        )


def insert(email: InboundEmail, uid: int | None = None) -> int | None:
    """Store a freshly fetched message. Returns None when it is already known."""
    status = STATUS_INGESTED if email.needs_analysis else STATUS_SKIPPED
    with connect() as conn:
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO emails
                (message_id, thread_key, uid, sender, sender_name, recipients,
                 subject, body, received_at, prefilter, status, ingested_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                email.message_id,
                email.thread_key,
                uid,
                email.sender,
                email.sender_name,
                email.recipients,
                email.subject,
                email.body,
                email.received_at,
                email.prefilter,
                status,
                now(),
            ),
        )
        return int(cursor.lastrowid) if cursor.rowcount else None


def save_analysis(
    email_id: int,
    *,
    summary: str,
    category: str,
    needs_reply: bool,
    urgency: str,
    proposed_action: str,
    draft_reply: str,
    confidence: float,
    reasoning: str,
) -> None:
    with connect() as conn:
        conn.execute(
            """
            UPDATE emails
               SET summary = ?, category = ?, needs_reply = ?, urgency = ?,
                   proposed_action = ?, draft_reply = ?, confidence = ?,
                   reasoning = ?, status = ?
             WHERE id = ?
            """,
            (
                summary,
                category,
                int(needs_reply),
                urgency,
                proposed_action,
                draft_reply,
                confidence,
                reasoning,
                STATUS_ANALYZED,
                email_id,
            ),
        )


def save_decision(email_id: int, decision: str, reason: str) -> None:
    status = STATUS_PENDING if decision == "approve" else STATUS_ANALYZED
    with connect() as conn:
        conn.execute(
            "UPDATE emails SET decision = ?, decision_reason = ?, status = ? WHERE id = ?",
            (decision, reason, status, email_id),
        )


def auto_sends_since(cutoff: str) -> int:
    """How many replies the service has sent on its own since the cutoff."""
    with connect() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) FROM emails
             WHERE final_action = 'sent' AND resolved_by = 'ai' AND resolved_at >= ?
            """,
            (cutoff,),
        ).fetchone()
        return int(row[0])


def update_draft(email_id: int, draft: str) -> None:
    """Replace the drafted reply, e.g. after a reviewer rewrote it from Telegram."""
    with connect() as conn:
        conn.execute("UPDATE emails SET draft_reply = ? WHERE id = ?", (draft, email_id))


def mark_awaiting(email_id: int, resume_url: str) -> bool:
    with connect() as conn:
        cursor = conn.execute(
            "UPDATE emails SET status = ?, resume_url = ? WHERE id = ?",
            (STATUS_PENDING, resume_url, email_id),
        )
        return cursor.rowcount > 0


def finish(
    email_id: int,
    *,
    final_action: str,
    final_reply: str,
    resolved_by: str,
) -> None:
    with connect() as conn:
        conn.execute(
            """
            UPDATE emails
               SET final_action = ?, final_reply = ?, resolved_by = ?,
                   status = ?, resolved_at = ?
             WHERE id = ?
            """,
            (final_action, final_reply, resolved_by, STATUS_DONE, now(), email_id),
        )


def get(email_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
        return dict(row) if row else None


def list_by_status(status: str) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM emails WHERE status = ? ORDER BY id", (status,)
        ).fetchall()
        return [dict(row) for row in rows]


def list_recent(limit: int = 30) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM emails ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(row) for row in rows]


def thread_history(thread_key: str, before_id: int) -> list[dict[str, Any]]:
    """Earlier messages in the same thread, oldest first."""
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT subject, sender, body, final_reply
              FROM emails
             WHERE thread_key = ? AND id < ?
             ORDER BY id
            """,
            (thread_key, before_id),
        ).fetchall()
        return [dict(row) for row in rows]


def since_last_digest() -> list[dict[str, Any]]:
    """Messages that have not been reported yet, oldest first."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM emails WHERE digest_sent_at IS NULL ORDER BY id"
        ).fetchall()
        return [dict(row) for row in rows]


def mark_digested(email_ids: list[int]) -> None:
    if not email_ids:
        return
    placeholders = ",".join("?" * len(email_ids))
    with connect() as conn:
        conn.execute(
            f"UPDATE emails SET digest_sent_at = ? WHERE id IN ({placeholders})",
            (now(), *email_ids),
        )


def counts_by_status() -> dict[str, int]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS count FROM emails GROUP BY status"
        ).fetchall()
        return {row["status"]: row["count"] for row in rows}


def _tally(conn, column: str, where: str = "") -> dict[str, int]:
    rows = conn.execute(
        f"SELECT {column} AS key, COUNT(*) AS count FROM emails "
        f"WHERE {column} IS NOT NULL {where} GROUP BY key ORDER BY count DESC, key"
    ).fetchall()
    return {row["key"]: row["count"] for row in rows}


def overview() -> dict[str, Any]:
    with connect() as conn:
        total = conn.execute("SELECT COUNT(*) FROM emails").fetchone()[0]
        needs_reply = conn.execute(
            "SELECT COUNT(*) FROM emails WHERE needs_reply = 1"
        ).fetchone()[0]
        statuses = {
            row["status"]: row["count"]
            for row in conn.execute(
                "SELECT status, COUNT(*) AS count FROM emails GROUP BY status"
            ).fetchall()
        }
        by_category = _tally(conn, "category")
        by_action = _tally(conn, "final_action")
        by_decider = _tally(conn, "resolved_by")
        analysed = conn.execute(
            "SELECT AVG(confidence) FROM emails WHERE confidence IS NOT NULL"
        ).fetchone()[0]

    return {
        "total": total,
        "needs_reply": needs_reply,
        "pending": statuses.get(STATUS_PENDING, 0),
        "done": statuses.get(STATUS_DONE, 0),
        "skipped_by_headers": statuses.get(STATUS_SKIPPED, 0),
        "by_category": by_category,
        "by_action": by_action,
        "handled_automatically": by_decider.get("ai", 0),
        "handled_by_a_person": by_decider.get("human", 0),
        "average_confidence": round(analysed, 3) if analysed else 0.0,
    }
