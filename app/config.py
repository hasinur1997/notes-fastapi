"""Environment configuration, validated once at startup.

The rest of the code reads configuration from the exported `settings` object, never from
`os.environ` directly. Variable names match notes-api, except DATABASE_URL replaces MONGO_URI.
"""
import re
import sys
from pathlib import Path

from pydantic import AnyHttpUrl, Field, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent

_DURATION_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}


def parse_duration(value: str) -> int:
    """Converts a lifetime such as `1d`, `12h`, `30m` or `3600` (seconds) into seconds.

    Raises:
        ValueError: If the text is not a number with an optional s/m/h/d/w unit.
    """
    match = re.fullmatch(r"(\d+)\s*([smhdw]?)", value.strip())
    if not match:
        raise ValueError("must look like 1d, 12h, 30m or 3600")
    return int(match.group(1)) * _DURATION_UNITS.get(match.group(2) or "s", 1)


def normalize_database_url(url: str) -> str:
    """Rewrites postgres:// and postgresql:// URLs to the asyncpg driver form SQLAlchemy needs."""
    return re.sub(r"^postgres(ql)?(\+\w+)?://", "postgresql+asyncpg://", url)


class Settings(BaseSettings):
    """Validated application configuration."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    PORT: int = Field(5000, gt=0)
    NODE_ENV: str = Field("development", pattern=r"^(development|production|test)$")
    DATABASE_URL: str = Field(..., pattern=r"^postgres(ql)?(\+\w+)?://")
    JWT_SECRET: str = Field(..., min_length=32)
    JWT_EXPIRES_IN: str = "1d"
    CORS_ORIGIN: str = "http://localhost:3000"
    ADMIN_NAME: str = Field("Admin", min_length=1)
    ADMIN_EMAIL: str | None = None
    ADMIN_PASSWORD: str | None = None
    CLOUDINARY_CLOUD_NAME: str | None = None
    CLOUDINARY_API_KEY: str | None = None
    CLOUDINARY_API_SECRET: str | None = None
    APP_URL: AnyHttpUrl = AnyHttpUrl("http://localhost:3000")
    SMTP_HOST: str | None = None
    SMTP_PORT: int = Field(587, gt=0)
    SMTP_SECURE: bool = False
    SMTP_USER: str | None = None
    SMTP_PASS: str | None = None
    MAIL_FROM: str = Field("Notes <no-reply@notes.local>", min_length=3)
    UPLOAD_DIR: str = str(PROJECT_ROOT / "uploads")

    @field_validator("JWT_EXPIRES_IN")
    @classmethod
    def _check_expiry(cls, value: str) -> str:
        parse_duration(value)
        return value

    @field_validator(
        "ADMIN_EMAIL", "ADMIN_PASSWORD", "CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY",
        "CLOUDINARY_API_SECRET", "SMTP_HOST", "SMTP_USER", "SMTP_PASS", mode="before",
    )
    @classmethod
    def _empty_is_none(cls, value):
        """`KEY=` lines in .env mean "not set"."""
        return None if value == "" else value

    @property
    def is_production(self) -> bool:
        """True when NODE_ENV is production."""
        return self.NODE_ENV == "production"

    @property
    def cors_origins(self) -> list[str]:
        """Allowed browser origins as a list."""
        return [item.strip() for item in self.CORS_ORIGIN.split(",") if item.strip()]

    @property
    def async_database_url(self) -> str:
        """DATABASE_URL in the asyncpg form SQLAlchemy needs."""
        return normalize_database_url(self.DATABASE_URL)

    @property
    def jwt_ttl_seconds(self) -> int:
        """Access token lifetime in seconds."""
        return parse_duration(self.JWT_EXPIRES_IN)

    @property
    def use_cloudinary(self) -> bool:
        """True when all three Cloudinary values are set."""
        return bool(self.CLOUDINARY_CLOUD_NAME and self.CLOUDINARY_API_KEY and self.CLOUDINARY_API_SECRET)


def _load() -> Settings:
    try:
        return Settings()
    except ValidationError as err:
        details = "\n".join(f"  - {'.'.join(map(str, e['loc']))}: {e['msg']}" for e in err.errors())
        sys.stderr.write(
            f"Invalid environment variables:\n{details}\n\n"
            "Copy .env.example to .env and fill in the values (DATABASE_URL, JWT_SECRET, ...).\n"
        )
        raise SystemExit(1) from None


settings = _load()
