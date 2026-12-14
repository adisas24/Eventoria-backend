from __future__ import annotations

from datetime import UTC, date, datetime

from pydantic_settings import SettingsConfigDict

from app.auth.schemas.auth import CurrentUser
from app.config.settings import Settings
from app.users.models.user import UserRole
from app.utils.clock import IClock


class TestSettings(Settings):
    """Settings for tests: never reads `.env`, so a developer's local config cannot leak in."""

    model_config = SettingsConfigDict(env_file=None, use_enum_values=True, extra="allow")


def create_current_user(
    id: int = 1, email: str = "test@example.com", role: UserRole = UserRole.CLIENT
) -> CurrentUser:
    return CurrentUser(
        id=id,
        email=email,
        display_name="Test User",
        role=role,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


class FixedClock(IClock):
    """A frozen "today" in Europe/Podgorica, so date rules are tested at any real date (ADR-020)."""

    def __init__(self, today: date) -> None:
        self._today = today

    def today(self) -> date:
        return self._today
