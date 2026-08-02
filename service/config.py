"""Runtime configuration, read once from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal, get_args

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

Category = Literal["billing", "technical", "refund", "spam", "other"]
Priority = Literal["low", "medium", "high"]
ResolvedBy = Literal["ai", "human"]

CATEGORIES = get_args(Category)
PRIORITIES = get_args(Priority)

EmailCategory = Literal[
    "client",
    "recruiter",
    "invoice",
    "notification",
    "newsletter",
    "personal",
    "spam",
    "other",
]
Urgency = Literal["now", "today", "this_week", "none"]
ProposedAction = Literal["archive", "label_only", "reply", "escalate"]

EMAIL_CATEGORIES = get_args(EmailCategory)
URGENCIES = get_args(Urgency)
PROPOSED_ACTIONS = get_args(ProposedAction)


@dataclass(frozen=True)
class Settings:
    anthropic_api_key: str
    anthropic_model: str
    confidence_threshold: float
    telegram_bot_token: str
    telegram_chat_id: str
    database_path: Path
    policy_path: Path
    imap_host: str
    imap_port: int
    imap_user: str
    imap_password: str
    imap_ssl: bool
    imap_folder: str
    imap_drafts_folder: str
    imap_archive_folder: str
    archive_enabled: bool
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    smtp_starttls: bool
    mail_signature: str
    mailbox_address: str

    @property
    def telegram_enabled(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_chat_id)

    @property
    def mailbox_enabled(self) -> bool:
        return bool(self.imap_host and self.imap_user)

    @property
    def smtp_enabled(self) -> bool:
        return bool(self.smtp_host)


def _flag(name: str, *, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@lru_cache
def get_settings() -> Settings:
    database_path = Path(os.getenv("DATABASE_PATH", "data/triage.db"))
    if not database_path.is_absolute():
        database_path = BASE_DIR / database_path
    policy_path = Path(os.getenv("POLICY_PATH", "policy.json"))
    if not policy_path.is_absolute():
        policy_path = BASE_DIR / policy_path
    return Settings(
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        anthropic_model=os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001"),
        confidence_threshold=float(os.getenv("CONFIDENCE_THRESHOLD", "0.8")),
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", ""),
        database_path=database_path,
        policy_path=policy_path,
        imap_host=os.getenv("IMAP_HOST", ""),
        imap_port=int(os.getenv("IMAP_PORT", "993")),
        imap_user=os.getenv("IMAP_USER", ""),
        imap_password=os.getenv("IMAP_PASSWORD", ""),
        imap_ssl=_flag("IMAP_SSL", default=True),
        imap_folder=os.getenv("IMAP_FOLDER", "INBOX"),
        imap_drafts_folder=os.getenv("IMAP_DRAFTS_FOLDER", "Drafts"),
        imap_archive_folder=os.getenv("IMAP_ARCHIVE_FOLDER", "Archive"),
        archive_enabled=_flag("ARCHIVE_ENABLED", default=False),
        smtp_host=os.getenv("SMTP_HOST", ""),
        smtp_port=int(os.getenv("SMTP_PORT", "587")),
        smtp_user=os.getenv("SMTP_USER", os.getenv("IMAP_USER", "")),
        smtp_password=os.getenv("SMTP_PASSWORD", os.getenv("IMAP_PASSWORD", "")),
        smtp_starttls=_flag("SMTP_STARTTLS", default=True),
        mail_signature=os.getenv("MAIL_SIGNATURE", ""),
        mailbox_address=os.getenv("MAILBOX_ADDRESS", os.getenv("IMAP_USER", "")),
    )
