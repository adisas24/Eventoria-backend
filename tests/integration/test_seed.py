from __future__ import annotations

import logging
from collections.abc import Callable, Generator
from unittest.mock import create_autospec

import pytest
from fastapi.testclient import TestClient

from app.config.settings import DBSettings, Settings
from app.listings.services.listing import IListingService
from app.seed import (
    DEMO_EMAIL,
    DEMO_LISTINGS,
    ORGANIZER_EMAIL,
    STAFF_EMAIL,
    SeedNotAllowedError,
    seed,
)
from app.utils.di import add_to_di_container, get_from_di_container, remove_from_di_container


def printed_password(stderr: str, email: str = DEMO_EMAIL) -> str:
    lines = [line for line in stderr.splitlines() if f"{email} password (shown once)" in line]
    assert len(lines) == 1, stderr
    return lines[0].rsplit(": ", 1)[1]


def login(client: TestClient, password: str, email: str = DEMO_EMAIL) -> dict[str, str]:
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def listings(client: TestClient) -> list[dict[str, object]]:
    items: list[dict[str, object]] = client.get("/api/listings").json()["items"]
    return items


def demo_user_exists(client: TestClient) -> bool:
    """Registering the demo email succeeds only when no such user exists (then the test DB is reset)."""
    response = client.post(
        "/api/auth/register",
        json={"email": DEMO_EMAIL, "password": "probe-password", "displayName": "Probe"},
    )
    # Any other status would make the answer meaningless, so it fails the test instead.
    assert response.status_code in {201, 409}, response.text
    return response.status_code == 409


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


@pytest.fixture(autouse=True)
def dev_environment(use_environment: Callable[[str], None]) -> None:
    """The suite runs as ENVIRONMENT=test; the seed only runs in dev, so these tests switch to it."""
    use_environment("dev")


def test_seed_creates_demo_data_and_prints_a_working_password_once(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    seed()

    login(client, printed_password(capsys.readouterr().err))
    assert len(listings(client)) == len(DEMO_LISTINGS)


def test_seed_twice_changes_nothing_and_prints_no_password(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    seed()
    password = printed_password(capsys.readouterr().err)

    seed()

    assert "password" not in capsys.readouterr().err
    login(client, password)  # the existing password still works
    assert len(listings(client)) == len(DEMO_LISTINGS)


def test_seed_with_existing_user_and_no_listings_creates_listings_owned_by_it(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    seed()
    headers = login(client, printed_password(capsys.readouterr().err))
    demo_user_id = client.get("/api/auth/me", headers=headers).json()["id"]
    for listing in listings(client):
        assert client.delete(f"/api/listings/{listing['id']}", headers=headers).status_code == 204

    seed()

    assert "password" not in capsys.readouterr().err  # the user existed: no new password
    recreated = listings(client)
    assert len(recreated) == len(DEMO_LISTINGS)
    assert {listing["ownerId"] for listing in recreated} == {demo_user_id}


def test_seed_never_logs_the_password(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    with caplog.at_level(logging.DEBUG):
        seed()

    stderr = capsys.readouterr().err
    for email in (DEMO_EMAIL, ORGANIZER_EMAIL, STAFF_EMAIL):
        assert printed_password(stderr, email) not in caplog.text


def test_seed_rolled_back_prints_no_password(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    failing_listing_service = create_autospec(IListingService, instance=True)
    failing_listing_service.list.return_value.total = 0
    failing_listing_service.create.side_effect = RuntimeError("listing insert failed")
    add_to_di_container(IListingService, failing_listing_service)
    try:
        with pytest.raises(RuntimeError, match="listing insert failed"):
            seed()
    finally:
        remove_from_di_container(IListingService)

    assert "password" not in capsys.readouterr().err
    # The demo user was rolled back with the listings: a second seed creates it again.
    seed()
    login(client, printed_password(capsys.readouterr().err))


@pytest.mark.parametrize("environment", ["production", "test", "Dev"])
def test_seed_outside_dev_is_refused_and_writes_nothing(
    client: TestClient,
    capsys: pytest.CaptureFixture[str],
    use_environment: Callable[[str], None],
    environment: str,
) -> None:
    use_environment(environment)

    with pytest.raises(SeedNotAllowedError, match=repr(environment)):
        seed()

    assert capsys.readouterr().err == ""
    assert listings(client) == []
    assert not demo_user_exists(client)


TEAM = [(ORGANIZER_EMAIL, "ORGANIZER"), (STAFF_EMAIL, "STAFF")]


@pytest.mark.parametrize(("email", "role"), TEAM)
def test_seed_creates_a_dev_team_account_that_can_sign_in(
    client: TestClient, capsys: pytest.CaptureFixture[str], email: str, role: str
) -> None:
    seed()

    headers = login(client, printed_password(capsys.readouterr().err, email), email)
    me = client.get("/api/auth/me", headers=headers).json()
    assert me["role"] == role


@pytest.mark.parametrize(("email", "role"), TEAM)
def test_seed_twice_creates_one_team_account_and_prints_no_password(
    client: TestClient, capsys: pytest.CaptureFixture[str], email: str, role: str
) -> None:
    seed()
    password = printed_password(capsys.readouterr().err, email)

    seed()

    assert "password" not in capsys.readouterr().err
    headers = login(client, password, email)  # the first password still works
    assert client.get("/api/auth/me", headers=headers).json()["role"] == role


@pytest.mark.parametrize(("email", "role"), TEAM)
def test_seed_never_promotes_an_existing_client(
    client: TestClient,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    email: str,
    role: str,
) -> None:
    # Someone registered the team email first, as a normal client.
    response = client.post(
        "/api/auth/register",
        json={"email": email, "password": "their-own-password", "displayName": "Ana"},
    )
    assert response.status_code == 201

    with caplog.at_level(logging.WARNING):
        seed()

    assert f"{email} password" not in capsys.readouterr().err
    assert f"not changed to {role}" in caplog.text
    headers = login(client, "their-own-password", email)
    assert client.get("/api/auth/me", headers=headers).json()["role"] == "CLIENT"
