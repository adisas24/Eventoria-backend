"""rotate_dev_passwords: dev only, dry run by default, changes only the seeded team accounts' passwords."""

from __future__ import annotations

import io
from collections.abc import Callable, Generator, Iterator

import pytest
from fastapi.testclient import TestClient

from app.config.settings import DBSettings, Settings
from app.dev_passwords import PasswordRejectedError, RotationNotAllowedError, rotate_dev_passwords
from app.seed import ORGANIZER_EMAIL, STAFF_EMAIL
from app.users.models.user import UserRole
from app.utils.di import add_to_di_container, get_from_di_container
from tests.integration.conftest import register, team_headers

pytestmark = pytest.mark.integration

ORGANIZER_PASSWORD = "organizer-new-secret"
STAFF_PASSWORD = "staff-new-secret-123"


@pytest.fixture
def use_environment() -> Generator[Callable[[str], None]]:
    previous = get_from_di_container(Settings)

    def switch(environment: str) -> None:
        settings = previous.model_copy(update={"ENVIRONMENT": environment})
        add_to_di_container(Settings, settings)
        add_to_di_container(DBSettings, settings)

    yield switch
    add_to_di_container(Settings, previous)
    add_to_di_container(DBSettings, previous)


@pytest.fixture
def team(client: TestClient, use_environment: Callable[[str], None]) -> None:
    team_headers(client, ORGANIZER_EMAIL, UserRole.ORGANIZER)  # password "team-secret-123"
    team_headers(client, STAFF_EMAIL, UserRole.STAFF)
    use_environment("dev")


def answers(*values: str) -> Callable[[str], str]:
    """Stands in for the hidden prompt; fails the test if asked more often than expected."""
    queue: Iterator[str] = iter(values)
    return lambda _prompt: next(queue)


def can_login(client: TestClient, email: str, password: str) -> bool:
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    return response.status_code == 200


@pytest.mark.usefixtures("team")
def test_a_dry_run_changes_nothing(client: TestClient) -> None:
    out = io.StringIO()

    changed = rotate_dev_passwords(execute=False, ask=answers(), out=out)

    assert changed == [ORGANIZER_EMAIL, STAFF_EMAIL]
    assert "Dry run: nothing changed" in out.getvalue()
    assert can_login(client, ORGANIZER_EMAIL, "team-secret-123")
    assert can_login(client, STAFF_EMAIL, "team-secret-123")


@pytest.mark.usefixtures("team")
def test_execute_sets_the_new_passwords_and_keeps_the_roles(client: TestClient) -> None:
    out = io.StringIO()

    rotate_dev_passwords(
        execute=True,
        ask=answers(ORGANIZER_PASSWORD, ORGANIZER_PASSWORD, STAFF_PASSWORD, STAFF_PASSWORD),
        out=out,
    )

    assert can_login(client, ORGANIZER_EMAIL, ORGANIZER_PASSWORD)
    assert can_login(client, STAFF_EMAIL, STAFF_PASSWORD)
    assert not can_login(client, ORGANIZER_EMAIL, "team-secret-123")
    login = client.post(
        "/api/auth/login", json={"email": STAFF_EMAIL, "password": STAFF_PASSWORD}
    ).json()
    assert login["user"]["role"] == "STAFF"
    # The passwords themselves are never written out.
    assert ORGANIZER_PASSWORD not in out.getvalue()
    assert STAFF_PASSWORD not in out.getvalue()


@pytest.mark.usefixtures("team")
@pytest.mark.parametrize(
    "staff_entries",
    [(STAFF_PASSWORD, "something-else-123"), ("short", "short")],
)
def test_a_rejected_password_changes_nothing(
    client: TestClient, staff_entries: tuple[str, str]
) -> None:
    with pytest.raises(PasswordRejectedError):
        rotate_dev_passwords(
            execute=True,
            ask=answers(ORGANIZER_PASSWORD, ORGANIZER_PASSWORD, *staff_entries),
            out=io.StringIO(),
        )

    # One transaction: the organizer's accepted password was rolled back too.
    assert can_login(client, ORGANIZER_EMAIL, "team-secret-123")
    assert can_login(client, STAFF_EMAIL, "team-secret-123")


def test_it_refuses_outside_development(
    client: TestClient, use_environment: Callable[[str], None]
) -> None:
    team_headers(client, ORGANIZER_EMAIL, UserRole.ORGANIZER)
    use_environment("prod")

    with pytest.raises(RotationNotAllowedError):
        rotate_dev_passwords(execute=True, ask=answers(), out=io.StringIO())

    assert can_login(client, ORGANIZER_EMAIL, "team-secret-123")


def test_missing_and_non_team_accounts_are_skipped_never_created(
    client: TestClient, use_environment: Callable[[str], None]
) -> None:
    # A client registered the organizer email first; the staff account does not exist.
    register(client, ORGANIZER_EMAIL)
    use_environment("dev")
    out = io.StringIO()

    changed = rotate_dev_passwords(execute=True, ask=answers(), out=out)

    assert changed == []
    assert "role is CLIENT, not ORGANIZER, skipped" in out.getvalue()
    assert f"{STAFF_EMAIL}: no such account, skipped" in out.getvalue()
    assert can_login(client, ORGANIZER_EMAIL, "secret123")  # the client's own password is untouched
    assert not can_login(client, STAFF_EMAIL, STAFF_PASSWORD)
