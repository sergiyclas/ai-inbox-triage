"""SQLite ticket log.

One connection per call: the workload is a handful of writes per ticket, and
short-lived connections keep the module free of thread-affinity rules.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from service.config import get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    subject         TEXT    NOT NULL,
    body            TEXT    NOT NULL,
    ai_category     TEXT    NOT NULL,
    ai_priority     TEXT    NOT NULL,
    confidence      REAL    NOT NULL,
    reasoning       TEXT    NOT NULL,
    final_category  TEXT,
    final_priority  TEXT,
    resolved_by     TEXT,
    status          TEXT    NOT NULL,
    resume_url      TEXT,
    notified        INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT    NOT NULL,
    resolved_at     TEXT
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def db_path() -> Path:
    return get_settings().database_path


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    # Several n8n executions classify tickets at the same time.
    conn.execute("PRAGMA busy_timeout=10000")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)


def insert_ticket(
    *,
    subject: str,
    body: str,
    category: str,
    priority: str,
    confidence: float,
    reasoning: str,
) -> int:
    with connect() as conn:
        cursor = conn.execute(
            """
            INSERT INTO tickets
                (subject, body, ai_category, ai_priority, confidence, reasoning,
                 status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'classified', ?)
            """,
            (subject, body, category, priority, confidence, reasoning, _now()),
        )
        return int(cursor.lastrowid)


def mark_pending(ticket_id: int, resume_url: str) -> bool:
    with connect() as conn:
        cursor = conn.execute(
            "UPDATE tickets SET status = 'pending', resume_url = ? WHERE id = ?",
            (resume_url, ticket_id),
        )
        return cursor.rowcount > 0


def record_human_decision(ticket_id: int, category: str, priority: str) -> None:
    with connect() as conn:
        conn.execute(
            """
            UPDATE tickets
               SET final_category = ?, final_priority = ?, resolved_by = 'human'
             WHERE id = ?
            """,
            (category, priority, ticket_id),
        )


def resolve_ticket(
    ticket_id: int,
    *,
    category: str,
    priority: str,
    resolved_by: str,
    notified: bool,
) -> None:
    with connect() as conn:
        conn.execute(
            """
            UPDATE tickets
               SET final_category = ?, final_priority = ?, resolved_by = ?,
                   status = 'resolved', notified = ?, resolved_at = ?
             WHERE id = ?
            """,
            (category, priority, resolved_by, int(notified), _now(), ticket_id),
        )


def get_ticket(ticket_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        return dict(row) if row else None


def list_pending() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM tickets WHERE status = 'pending' ORDER BY id"
        ).fetchall()
        return [dict(row) for row in rows]


def list_recent(limit: int = 20) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM tickets ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(row) for row in rows]


def stats() -> dict[str, Any]:
    with connect() as conn:
        total = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        resolved = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE status = 'resolved'"
        ).fetchone()[0]
        pending = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE status = 'pending'"
        ).fetchone()[0]
        by_category = {
            row["category"]: row["count"]
            for row in conn.execute(
                """
                SELECT COALESCE(final_category, ai_category) AS category,
                       COUNT(*) AS count
                  FROM tickets
                 GROUP BY category
                 ORDER BY count DESC, category
                """
            ).fetchall()
        }
        by_priority = {
            row["priority"]: row["count"]
            for row in conn.execute(
                """
                SELECT COALESCE(final_priority, ai_priority) AS priority,
                       COUNT(*) AS count
                  FROM tickets
                 GROUP BY priority
                """
            ).fetchall()
        }
        resolved_by = {
            row["resolved_by"]: row["count"]
            for row in conn.execute(
                """
                SELECT resolved_by, COUNT(*) AS count
                  FROM tickets
                 WHERE resolved_by IS NOT NULL
                 GROUP BY resolved_by
                """
            ).fetchall()
        }
        average_confidence = conn.execute(
            "SELECT AVG(confidence) FROM tickets"
        ).fetchone()[0]

    return {
        "total": total,
        "resolved": resolved,
        "pending": pending,
        "by_category": by_category,
        "by_priority": by_priority,
        "resolved_by_ai": resolved_by.get("ai", 0),
        "resolved_by_human": resolved_by.get("human", 0),
        "average_confidence": round(average_confidence, 3) if average_confidence else 0.0,
    }
