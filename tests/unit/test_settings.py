from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config.settings import DEV_JWT_SECRET_KEY
from tests.utils import TestSettings as SettingsForTests

pytestmark = pytest.mark.unit

STRONG_TEST_KEY = "k" * 32


@pytest.fixture(autouse=True)
def no_environment_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """The shell running the tests must not decide the outcome (`TestSettings` never reads `.env`)."""
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)


def test_missing_environment_is_refused() -> None:
    with pytest.raises(ValidationError) as exc_info:
        SettingsForTests(JWT_SECRET_KEY=STRONG_TEST_KEY)

    assert [error["loc"] for error in exc_info.value.errors()] == [("ENVIRONMENT",)]


def test_missing_environment_with_the_default_key_is_refused() -> None:
    with pytest.raises(ValidationError, match="ENVIRONMENT"):
        SettingsForTests()


def test_dev_accepts_the_default_key() -> None:
    settings = SettingsForTests(ENVIRONMENT="dev")

    assert settings.JWT_SECRET_KEY == DEV_JWT_SECRET_KEY


def test_non_dev_refuses_the_default_key() -> None:
    with pytest.raises(ValidationError, match="public development default"):
        SettingsForTests(ENVIRONMENT="production")


def test_non_dev_refuses_a_short_key() -> None:
    with pytest.raises(ValidationError, match="at least 32 bytes"):
        SettingsForTests(ENVIRONMENT="staging", JWT_SECRET_KEY="k" * 31)


def test_environment_typo_is_not_dev() -> None:
    with pytest.raises(ValidationError, match="public development default"):
        SettingsForTests(ENVIRONMENT="Dev")


def test_missing_environment_error_never_echoes_the_key() -> None:
    with pytest.raises(ValidationError) as exc_info:
        SettingsForTests(JWT_SECRET_KEY="SENTINEL-key-that-must-not-leak-0123456789")

    assert "SENTINEL" not in str(exc_info.value)


def test_short_key_error_never_echoes_the_key() -> None:
    with pytest.raises(ValidationError) as exc_info:
        SettingsForTests(ENVIRONMENT="production", JWT_SECRET_KEY="SENTINEL-short")

    assert "SENTINEL" not in str(exc_info.value)


def test_non_dev_accepts_a_strong_key() -> None:
    settings = SettingsForTests(ENVIRONMENT="production", JWT_SECRET_KEY=STRONG_TEST_KEY)

    assert settings.ENVIRONMENT == "production"
