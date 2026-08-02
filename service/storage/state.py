"""A tiny key-value corner of the database for things like a poll cursor."""

from __future__ import annotations

from service.storage.connection import connect, now

SCHEMA = """
CREATE TABLE IF NOT EXISTS service_state (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


def get(key: str, default: str = "") -> str:
    with connect() as conn:
        row = conn.execute("SELECT value FROM service_state WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default


def set(key: str, value: str) -> None:  # noqa: A001 - reads better than set_value here
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO service_state (key, value, updated_at) VALUES (?, ?, ?)
            ON CONFLICT (key) DO UPDATE SET value = excluded.value,
                                            updated_at = excluded.updated_at
            """,
            (key, value, now()),
        )
