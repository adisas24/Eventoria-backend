"""Integration tests run against a real database: a temporary SQLite file, created once per package.

Set DATABASE_URL (e.g. to a Postgres from `docker compose up -d db`) to run the same tests on it.
"""

from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.auth.services.auth import IAuthService
from app.config.settings import DBSettings, Settings
from app.database.base import Base
from app.database.session_factory import ISessionFactory, SessionFactory
from app.database.session_handler import db_session_handler
from app.listings.models.listing import Listing
from app.packages.models.event_package import EventPackage
from app.requests.models.event_request import EventRequest
from app.seeds.models.applied_seed import AppliedSeed
from app.tasks.models.task import Task
from app.tasks.models.task_report import TaskReport
from app.tasks.models.task_report_attachment import TaskReportAttachment
from app.users.models.user import User, UserRole
from app.utils.di import add_to_di_container, get_from_di_container

pytestmark = pytest.mark.integration


@pytest.fixture(scope="package")
def setup_db(tmp_path_factory: pytest.TempPathFactory) -> Generator[None]:
    previous_settings = get_from_di_container(Settings)
    previous_session_factory = get_from_di_container(ISessionFactory)

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        db_file: Path = tmp_path_factory.mktemp("db") / "test.db"
        database_url = f"sqlite:///{db_file}"

    new_settings = previous_settings.model_copy(update={"DATABASE_URL": database_url})
    add_to_di_container(Settings, new_settings)
    add_to_di_container(DBSettings, new_settings)
    add_to_di_container(ISessionFactory, SessionFactory(new_settings))

    yield

    add_to_di_container(Settings, previous_settings)
    add_to_di_container(DBSettings, previous_settings)
    add_to_di_container(ISessionFactory, previous_session_factory)


@pytest.fixture(scope="package", autouse=True)
def tables(setup_db: None) -> Generator[None]:  # noqa: ARG001
    session_factory = get_from_di_container(ISessionFactory)

    # Tests build the schema from the models; the app itself only ever uses migrations (ADR-004).
    Base.metadata.create_all(bind=session_factory.engine)

    yield

    Base.metadata.drop_all(bind=session_factory.engine)


@pytest.fixture(autouse=True)
def clean_tables() -> Generator[None]:
    """Every test starts from empty tables, so tests cannot depend on each other's rows."""
    yield
    session_factory = get_from_di_container(ISessionFactory)
    with session_factory() as session:
        # Packages first: their RESTRICT foreign key to users would block deleting a user (ADR-019);
        # the package child rows go with them through ON DELETE CASCADE.
        session.execute(delete(TaskReportAttachment))  # RESTRICT to reports and tasks
        session.execute(delete(TaskReport))  # RESTRICT to tasks: reports before tasks
        session.execute(delete(Task))  # RESTRICT to requests and users
        session.execute(delete(EventRequest))  # its RESTRICT to packages comes first
        session.execute(delete(EventPackage))
        session.execute(delete(AppliedSeed))
        session.execute(delete(Listing))
        session.execute(delete(User))
        session.commit()


def register(client: TestClient, email: str) -> dict[str, str]:
    response = client.post(
        "/api/auth/register",
        json={"email": email, "password": "secret123", "displayName": email.split("@")[0]},
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture
def auth_headers(client: TestClient) -> dict[str, str]:
    return register(client, "ana@example.com")


@pytest.fixture
def other_auth_headers(client: TestClient) -> dict[str, str]:
    return register(client, "marko@example.com")


@pytest.fixture
def listing_id(client: TestClient, auth_headers: dict[str, str]) -> int:
    response = client.post(
        "/api/listings",
        json={"title": "PlayStation 5", "price": 380, "category": "consoles", "city": "Podgorica"},
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    return int(response.json()["id"])


@db_session_handler
def _provision(email: str, role: UserRole) -> None:
    # Team accounts have no public sign-up; tests provision them the way the dev seed does.
    get_from_di_container(IAuthService).provision_account(
        email=email, password="team-secret-123", display_name=email.split("@")[0], role=role
    )


def team_headers(client: TestClient, email: str, role: UserRole) -> dict[str, str]:
    _provision(email, role)
    response = client.post("/api/auth/login", json={"email": email, "password": "team-secret-123"})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture
def organizer_headers(client: TestClient) -> dict[str, str]:
    return team_headers(client, "olivera@example.com", UserRole.ORGANIZER)


@pytest.fixture
def staff_headers(client: TestClient) -> dict[str, str]:
    return team_headers(client, "stefan@example.com", UserRole.STAFF)
