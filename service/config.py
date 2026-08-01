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


@dataclass(frozen=True)
class Settings:
    anthropic_api_key: str
    anthropic_model: str
    confidence_threshold: float
    telegram_bot_token: str
    telegram_chat_id: str
    database_path: Path

    @property
    def telegram_enabled(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_chat_id)


@lru_cache
def get_settings() -> Settings:
    database_path = Path(os.getenv("DATABASE_PATH", "data/tickets.db"))
    if not database_path.is_absolute():
        database_path = BASE_DIR / database_path
    return Settings(
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        anthropic_model=os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001"),
        confidence_threshold=float(os.getenv("CONFIDENCE_THRESHOLD", "0.8")),
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", ""),
        database_path=database_path,
    )
