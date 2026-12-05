from __future__ import annotations

import os
from dataclasses import dataclass


def _positive_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("VOICEGUARD_DATABASE_URL", "")
    auth_secret: str = os.getenv("VOICEGUARD_AUTH_SECRET", "")
    max_request_bytes: int = _positive_int("VOICEGUARD_MAX_REQUEST_BYTES", 32_768)
    rate_limit_per_minute: int = _positive_int("VOICEGUARD_RATE_LIMIT_PER_MINUTE", 120)
    max_page_size: int = _positive_int("VOICEGUARD_MAX_PAGE_SIZE", 100)
    environment: str = os.getenv("VOICEGUARD_ENVIRONMENT", "development")

    def validate_production(self) -> None:
        if self.environment.lower() in {"production", "prod"}:
            if len(self.auth_secret.encode("utf-8")) < 32:
                raise ValueError("VOICEGUARD_AUTH_SECRET must be at least 32 bytes in production")
            if not self.database_url.startswith("postgresql"):
                raise ValueError("production requires VOICEGUARD_DATABASE_URL to be PostgreSQL")
