"""The 9 frontend packages through `poetry run seed`: verbatim, idempotent, ledger-driven."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, update

from app.config.settings import DBSettings, Settings
from app.database.session_factory import ISessionFactory
from app.packages.models.event_package import EventPackage
from app.seed import ORGANIZER_EMAIL, seed
from app.seeds.event_packages import load_seed_packages
from app.seeds.models.applied_seed import AppliedSeed
from app.utils.di import add_to_di_container, get_from_di_container

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def dev_environment() -> Generator[None]:
    # The suite runs as ENVIRONMENT=test; the seed only runs in dev.
    previous = get_from_di_container(Settings)
    dev = previous.model_copy(update={"ENVIRONMENT": "dev"})
    add_to_di_container(Settings, dev)
    add_to_di_container(DBSettings, dev)
    yield
    add_to_di_container(Settings, previous)
    add_to_di_container(DBSettings, previous)


def db_session() -> Any:
    return get_from_di_container(ISessionFactory)()


def package_count() -> int:
    with db_session() as session:
        return int(session.scalar(select(func.count()).select_from(EventPackage)) or 0)


def test_seed_creates_the_nine_frontend_packages_verbatim(client: TestClient) -> None:
    seed()

    with db_session() as session:
        statuses = sorted(session.scalars(select(EventPackage.status)))
    assert statuses == ["ARCHIVED", "DRAFT"] + ["PUBLISHED"] * 7

    public = client.get("/api/packages?size=50").json()
    assert public["total"] == 7
    # The mock's newest-first order: the seed inserts oldest first.
    expected_titles = [
        p["title"]
        for p in sorted(load_seed_packages(), key=lambda p: p["mockCreatedAt"], reverse=True)
        if p["status"] == "PUBLISHED"
    ]
    assert [p["title"] for p in public["items"]] == expected_titles

    garden = next(p for p in public["items"] if p["title"] == "Garden Wedding at Villa Miločer")
    source = next(p for p in load_seed_packages() if p["title"] == garden["title"])
    assert garden["priceFrom"] == 8500  # 1500 + 2000 + 3400 + 800 + 800
    for field in ("summary", "description", "includedServices", "extras", "galleryImageUrls"):
        expected = source[field]
        if field in ("includedServices", "extras"):
            expected = [{**item, "price": float(item["price"])} for item in expected]
        assert garden[field] == expected, field


def test_seed_owner_is_the_dev_organizer() -> None:
    seed()

    with db_session() as session:
        owners = set(session.scalars(select(EventPackage.created_by_id)))
    assert len(owners) == 1


def test_seed_twice_creates_no_duplicates() -> None:
    seed()
    seed()

    assert package_count() == 9


def test_a_renamed_seed_package_is_not_created_again() -> None:
    seed()
    with db_session() as session:
        package = session.scalar(
            select(EventPackage).where(EventPackage.title == "Christening Brunch")
        )
        assert package is not None
        package.title = "Our Christening Brunch"
        session.commit()

    seed()

    assert package_count() == 9


def test_a_removed_seed_package_is_not_restored() -> None:
    seed()
    with db_session() as session:
        session.execute(delete(EventPackage).where(EventPackage.title == "Christening Brunch"))
        session.commit()

    seed()

    assert package_count() == 8


def test_a_title_clash_skips_that_package_and_a_later_run_adds_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    seed()
    with db_session() as session:
        # As if the seed had never reached "Christening Brunch", while an organizer's own package
        # already uses that title (case-insensitively).
        session.execute(delete(EventPackage).where(EventPackage.title == "Christening Brunch"))
        session.execute(
            delete(AppliedSeed).where(AppliedSeed.seed_key == "package:christening-brunch")
        )
        session.execute(
            update(EventPackage)
            .where(EventPackage.title == "Rooftop Evening Soirée")
            .values(title="christening brunch", title_key="christening brunch")
        )
        session.commit()

    seed()

    assert "title 'Christening Brunch' is taken" in caplog.text
    assert package_count() == 8  # skipped: the organizer's package is untouched

    with db_session() as session:  # the title becomes free again
        session.execute(
            update(EventPackage)
            .where(EventPackage.title == "christening brunch")
            .values(title="Rooftop Evening Soirée", title_key="rooftop evening soirée")
        )
        session.commit()

    seed()

    assert package_count() == 9  # no ledger row was written, so the later run adds it


def test_seed_without_an_organizer_creates_no_packages(client: TestClient) -> None:
    # Someone registered the organizer email first, as a client: no owner, so no packages.
    response = client.post(
        "/api/auth/register",
        json={"email": ORGANIZER_EMAIL, "password": "their-own-password", "displayName": "Ana"},
    )
    assert response.status_code == 201

    seed()

    assert package_count() == 0
