"""Application settings loaded from environment variables (and backend/.env)."""

from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_SECRET_KEY = "dev-only-insecure-secret-key-change-me"
# Publicly known placeholders (in-code default and the values shipped in the .env examples).
PLACEHOLDER_SECRET_KEYS = frozenset(
    {DEFAULT_SECRET_KEY, "change-me-in-production", "change-me-to-a-long-random-string", ""}
)
MIN_SECRET_KEY_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # `KEY=` (as docker compose renders unset `${KEY:-}`) means "use the default".
        env_ignore_empty=True,
    )

    DATABASE_URL: str = "sqlite:///./onlinekurs.db"
    SECRET_KEY: str = DEFAULT_SECRET_KEY
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    CORS_ORIGINS: str = "http://localhost:5173"
    UPLOAD_DIR: Path = BACKEND_DIR / "uploads"
    MAX_UPLOAD_MB: int = 500
    ENVIRONMENT: Literal["development", "production"] = "development"
    BACKEND_URL: str = "http://localhost:8000"
    # Public address of the React app (payment providers send the buyer back here).
    # Empty: the first CORS origin.
    FRONTEND_URL: str = ""
    # Built frontend (frontend/dist) to serve from this app, for single-server deployments.
    FRONTEND_DIST: Path | None = None

    # Test checkout that marks a payment paid without real money. Empty: on in development only.
    PAYMENTS_TEST_MODE: bool | None = None
    # CLICK (SHOP API). All three of service id, merchant id and secret key enable it.
    CLICK_SERVICE_ID: str = ""
    CLICK_MERCHANT_ID: str = ""
    CLICK_SECRET_KEY: str = ""
    CLICK_MERCHANT_USER_ID: str = ""
    CLICK_CHECKOUT_URL: str = "https://my.click.uz/services/pay"
    # Payme Business (Merchant API). Merchant id and key enable it.
    PAYME_MERCHANT_ID: str = ""
    PAYME_KEY: str = ""
    # Sandbox: https://test.paycom.uz
    PAYME_CHECKOUT_URL: str = "https://checkout.paycom.uz"
    # Fiscal receipt data (IKPU code, package code, VAT %). Sent only when the codes are set.
    PAYME_IKPU_CODE: str = ""
    PAYME_PACKAGE_CODE: str = ""
    PAYME_VAT_PERCENT: int = 0

    @field_validator("UPLOAD_DIR", mode="after")
    @classmethod
    def _resolve_upload_dir(cls, value: Path) -> Path:
        if value.is_absolute():
            return value
        return (BACKEND_DIR / value).resolve()

    @field_validator("FRONTEND_DIST", mode="after")
    @classmethod
    def _resolve_frontend_dist(cls, value: Path | None) -> Path | None:
        if value is None or value.is_absolute():
            return value
        return (BACKEND_DIR / value).resolve()

    @field_validator(
        "BACKEND_URL", "FRONTEND_URL", "CLICK_CHECKOUT_URL", "PAYME_CHECKOUT_URL", mode="after"
    )
    @classmethod
    def _strip_trailing_slash(cls, value: str) -> str:
        return value.strip().rstrip("/")

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def is_insecure_secret(self) -> bool:
        """True for the dev default, documented placeholders or anything too short to sign with."""
        key = self.SECRET_KEY.strip()
        return key in PLACEHOLDER_SECRET_KEYS or len(key) < MIN_SECRET_KEY_LENGTH

    @property
    def is_development(self) -> bool:
        return self.ENVIRONMENT == "development"

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_MB * 1024 * 1024

    @property
    def frontend_base_url(self) -> str:
        if self.FRONTEND_URL:
            return self.FRONTEND_URL
        origins = self.cors_origins_list
        return origins[0].rstrip("/") if origins else self.BACKEND_URL

    @property
    def payments_test_mode(self) -> bool:
        if self.PAYMENTS_TEST_MODE is None:
            return self.is_development
        return self.PAYMENTS_TEST_MODE

    @property
    def click_enabled(self) -> bool:
        return all(
            value.strip()
            for value in (self.CLICK_SERVICE_ID, self.CLICK_MERCHANT_ID, self.CLICK_SECRET_KEY)
        )

    @property
    def payme_enabled(self) -> bool:
        return bool(self.PAYME_MERCHANT_ID.strip() and self.PAYME_KEY.strip())


settings = Settings()
