"""AuthService login with the repository mocked: an unknown email costs the same bcrypt work."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, create_autospec, patch

import bcrypt
import pytest

from app.auth.exceptions.auth import InvalidCredentialsException
from app.auth.password import hash_password
from app.auth.repositories.auth import IAuthRepository
from app.auth.schemas.auth import LoginRequestSchema
from app.auth.services.auth import AuthService
from app.config.settings import Settings
from app.users.models.user import User
from app.utils.di import get_from_di_container

pytestmark = pytest.mark.unit


def login_counting_bcrypt(user: User | None, password: str) -> int:
    repository = create_autospec(IAuthRepository, instance=True)
    repository.get_user_by_email.return_value = user
    service = AuthService(auth_repository=repository, settings=get_from_di_container(Settings))

    with patch("app.auth.password.bcrypt.checkpw", wraps=bcrypt.checkpw) as checkpw:
        with pytest.raises(InvalidCredentialsException):
            service.login(LoginRequestSchema(email="ana@example.com", password=password))
        return int(checkpw.call_count)


def test_unknown_email_runs_one_bcrypt_check_like_a_wrong_password() -> None:
    user = User(
        id=1,
        email="ana@example.com",
        password_hash=hash_password("the-real-password"),
        display_name="Ana",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )

    unknown_email_checks = login_counting_bcrypt(user=None, password="secret123")
    wrong_password_checks = login_counting_bcrypt(user=user, password="secret123")

    assert unknown_email_checks == wrong_password_checks == 1


def test_unknown_email_login_never_builds_a_hash_during_the_request() -> None:
    # The dummy hash exists before the first request, so even the first unknown email costs one check.
    repository = create_autospec(IAuthRepository, instance=True)
    repository.get_user_by_email.return_value = None
    service = AuthService(auth_repository=repository, settings=get_from_di_container(Settings))

    with (
        patch("app.auth.password.bcrypt.hashpw", wraps=bcrypt.hashpw) as hashpw,
        pytest.raises(InvalidCredentialsException),
    ):
        service.login(LoginRequestSchema(email="nobody@example.com", password="secret123"))

    hashpw.assert_not_called()


def test_unknown_email_gives_the_same_error_as_a_wrong_password() -> None:
    repository: Mock = create_autospec(IAuthRepository, instance=True)
    repository.get_user_by_email.return_value = None
    service = AuthService(auth_repository=repository, settings=get_from_di_container(Settings))

    with pytest.raises(InvalidCredentialsException) as exc_info:
        service.login(LoginRequestSchema(email="nobody@example.com", password="secret123"))

    assert exc_info.value.code == "invalid_credentials"


@pytest.mark.parametrize("server_only_method", ["get_user_by_email", "provision_account"])
def test_no_endpoint_calls_a_server_only_auth_method(server_only_method: str) -> None:
    # A lookup by email from an endpoint is an account oracle (frequent-mistakes, ADR-021), and
    # provision_account creates team accounts with any role; only trusted server-side code such as
    # the seed may call them.
    app_dir = Path(__file__).resolve().parents[2] / "app"
    callers = [
        str(path.relative_to(app_dir))
        for path in sorted(app_dir.glob("*/api/*.py"))
        if server_only_method in path.read_text(encoding="utf-8")
    ]

    assert callers == []
