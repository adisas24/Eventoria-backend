from __future__ import annotations

from typing import Self

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_ENVIRONMENT = "dev"
# Development default only: public in git, so it is refused in every other environment.
DEV_JWT_SECRET_KEY = "dev-only-secret-change-me-before-sharing"
MIN_JWT_SECRET_KEY_BYTES = 32


class DefaultJwtSecretKeyError(ValueError):
    def __init__(self, environment: str) -> None:
        super().__init__(
            f"JWT_SECRET_KEY is the public development default; set a random key when "
            f"ENVIRONMENT={environment!r}"
        )


class ShortJwtSecretKeyError(ValueError):
    def __init__(self, environment: str) -> None:
        super().__init__(
            f"JWT_SECRET_KEY must be at least {MIN_JWT_SECRET_KEY_BYTES} bytes when "
            f"ENVIRONMENT={environment!r}"
        )


class DBSettings(BaseSettings):
    """Database settings only: alembic and the session factory need nothing else."""

    # SQLite needs no setup. Postgres: postgresql+psycopg://app:app@localhost:5432/app
    DATABASE_URL: str = "sqlite:///./data/app.db"
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10

    # hide_input_in_errors: a validation error must not echo the collected values (JWT_SECRET_KEY,
    # DATABASE_URL with its password) into a terminal or a crash log.
    model_config = SettingsConfigDict(
        env_file=".env", use_enum_values=True, extra="ignore", hide_input_in_errors=True
    )


class Settings(DBSettings):
    # Required, no default: a server that forgets it must not start in the lenient dev mode.
    # Local development sets ENVIRONMENT=dev in .env.
    ENVIRONMENT: str

    # Set a random JWT_SECRET_KEY in .env for anything that leaves your laptop:
    # `python -c "import secrets; print(secrets.token_hex(32))"`.
    JWT_SECRET_KEY: str = DEV_JWT_SECRET_KEY
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    ALGORITHM: str = "HS256"

    # Task report attachments (private, never served as static files). Git-ignored; a deployment needs
    # persistent storage shared by every server instance here.
    UPLOAD_DIR: str = "./data/uploads"
    # Package photos uploaded by organizers; served publicly once a published package uses them, so they
    # live in their own folder, never next to the private report attachments. Git-ignored.
    PACKAGE_IMAGE_DIR: str = "./data/package-images"

    # NOTE: ALLOWED_ORIGINS='["http://localhost:5173","https://app.example.com"]'
    ALLOWED_ORIGINS: list[str] = ["http://localhost:5173"]

    @model_validator(mode="after")
    def _refuse_weak_jwt_key_outside_dev(self) -> Self:
        # Anyone who knows the public default could sign a token for any user, organizers included.
        if self.ENVIRONMENT == DEV_ENVIRONMENT:
            return self
        if self.JWT_SECRET_KEY == DEV_JWT_SECRET_KEY:
            raise DefaultJwtSecretKeyError(self.ENVIRONMENT)
        if len(self.JWT_SECRET_KEY.encode()) < MIN_JWT_SECRET_KEY_BYTES:
            raise ShortJwtSecretKeyError(self.ENVIRONMENT)
        return self
