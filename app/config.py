"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Load .env from project root if present without overriding explicit env vars
load_dotenv(BASE_DIR / ".env", override=False)


class Settings:
    """Centralized runtime settings."""

    def __init__(self) -> None:
        self.database_url: str = os.getenv(
            "DATABASE_URL", "sqlite:///./twiggy_genie.db"
        )
        self.jwt_secret: str = os.getenv(
            "JWT_SECRET", "dev-insecure-jwt-secret-change-me"
        )
        self.confirmation_ttl_seconds: int = int(
            os.getenv("CONFIRMATION_TTL_SECONDS", "300")
        )
        self.gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
        self.high_value_order_threshold: int = int(
            os.getenv("HIGH_VALUE_ORDER_THRESHOLD", "2000")
        )
        self.delivery_fee: int = int(os.getenv("DELIVERY_FEE", "30"))
        self.data_dir: Path = BASE_DIR / "data"
        self.base_dir: Path = BASE_DIR


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()


settings = get_settings()
