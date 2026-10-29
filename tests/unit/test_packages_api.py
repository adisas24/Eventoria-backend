"""API layer only: routing, auth, validation and what reaches the service. The service is a mock."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.auth.exceptions.auth import OrganizerOnlyException
from app.packages.exceptions.event_package import PackageNotFoundException
from app.packages.models.event_package import EventType, PackageStatus
from app.packages.schemas.event_package import (
    EventPackageOrganizerResponseSchema,
    EventPackageResponseSchema,
)
from app.users.models.user import UserRole
from app.utils.pagination import Page
from tests.utils import create_current_user

pytestmark = pytest.mark.unit

AUTH = {"Authorization": "Bearer token"}

FIELDS = {
    "id": 3,
    "title": "Garden Wedding",
    "summary": "An open-air ceremony among olive trees.",
    "description": "",
    "event_type": EventType.WEDDING,
    "price_from": Decimal("3500.50"),
    "min_guests": 60,
    "max_guests": 150,
    "included_services": [],
    "extras": [],
    "cover_image_url": None,
    "gallery_image_urls": [],
    "status": PackageStatus.PUBLISHED,
    "created_at": datetime(2026, 1, 1, tzinfo=UTC),
    "updated_at": datetime(2026, 1, 2, tzinfo=UTC),
}
PUBLIC = EventPackageResponseSchema.model_validate(FIELDS)
ORGANIZER = EventPackageOrganizerResponseSchema.model_validate({**FIELDS, "created_by_id": 9})

VALID_BODY = {
    "title": "Garden Wedding",
    "summary": "An open-air ceremony among olive trees.",
    "eventType": "WEDDING",
    "minGuests": 60,
    "maxGuests": 150,
    "includedServices": [{"name": "Venue", "price": 1500}],
}


def test_list_without_token_passes_no_user_and_returns_camel_case_numbers(
    client: TestClient, package_service: Mock
) -> None:
    package_service.list.return_value = Page(total=1, items=[PUBLIC], pages=1)

    response = client.get("/api/packages?search=garden&eventType=WEDDING&minPrice=10&guests=80")

    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["priceFrom"] == 3500.5  # a JSON number, not a string
    assert "createdById" not in item
    call = package_service.list.call_args.kwargs
    assert call["current_user"] is None
    assert call["status"] is None
    assert call["filters"].search == "garden"
    assert call["filters"].event_type == EventType.WEDDING
    assert call["filters"].min_price == Decimal(10)
    assert call["filters"].guests == 80


def test_organizer_list_keeps_created_by_id(
    client: TestClient, package_service: Mock, auth_service: Mock
) -> None:
    auth_service.get_current_user.return_value = create_current_user(9, role=UserRole.ORGANIZER)
    package_service.list.return_value = Page(total=1, items=[ORGANIZER], pages=1)

    response = client.get("/api/packages?status=DRAFT", headers=AUTH)

    assert response.json()["items"][0]["createdById"] == 9
    call = package_service.list.call_args.kwargs
    assert call["status"] == PackageStatus.DRAFT
    assert call["current_user"].role == UserRole.ORGANIZER


def test_min_price_above_max_price_is_422_max_price(
    client: TestClient, package_service: Mock
) -> None:
    response = client.get("/api/packages?minPrice=500&maxPrice=100")

    assert response.status_code == 422
    assert response.json() == {
        "detail": "Validation failed",
        "code": "validation_error",
        "fieldErrors": {"maxPrice": "Must be at least minPrice"},
    }
    package_service.list.assert_not_called()


def test_get_unknown_package_is_404_with_error_shape(
    client: TestClient, package_service: Mock
) -> None:
    package_service.get.side_effect = PackageNotFoundException()

    response = client.get("/api/packages/7")

    assert response.status_code == 404
    assert response.json() == {"detail": "Package not found", "code": "package_not_found"}
    assert package_service.get.call_args.kwargs == {"package_id": 7, "current_user": None}


@pytest.mark.parametrize(
    ("method", "path"),
    [("post", "/api/packages"), ("patch", "/api/packages/1"), ("post", "/api/packages/1/archive")],
)
def test_writes_without_a_token_are_401(
    client: TestClient, package_service: Mock, method: str, path: str
) -> None:
    response = client.request(method, path, json=VALID_BODY)

    assert response.status_code == 401
    assert response.json()["code"] == "not_authenticated"
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert package_service.method_calls == []  # rejected before the service


def test_create_passes_the_signed_in_user_and_returns_201(
    client: TestClient, package_service: Mock
) -> None:
    package_service.create.return_value = ORGANIZER

    response = client.post("/api/packages", json=VALID_BODY, headers=AUTH)

    assert response.status_code == 201
    assert response.json()["createdById"] == 9
    call = package_service.create.call_args.kwargs
    assert call["current_user"].id == 1
    assert call["data"].included_services[0].price == Decimal(1500)


def test_service_403_is_passed_through_with_its_code(
    client: TestClient, package_service: Mock
) -> None:
    package_service.archive.side_effect = OrganizerOnlyException()

    response = client.post("/api/packages/1/archive", headers=AUTH)

    assert response.status_code == 403
    assert response.json() == {"detail": "Only organizers can do this", "code": "organizer_only"}


def test_invalid_body_is_422_and_never_reaches_the_service(
    client: TestClient, package_service: Mock
) -> None:
    response = client.post(
        "/api/packages",
        json={**VALID_BODY, "minGuests": 200, "includedServices": []},
        headers=AUTH,
    )

    assert response.status_code == 422
    assert set(response.json()["fieldErrors"]) == {"maxGuests", "includedServices"}
    package_service.create.assert_not_called()


def test_patch_passes_only_the_sent_fields(client: TestClient, package_service: Mock) -> None:
    package_service.update.return_value = ORGANIZER

    response = client.patch("/api/packages/3", json={"status": "PUBLISHED"}, headers=AUTH)

    assert response.status_code == 200
    call = package_service.update.call_args.kwargs
    assert call["package_id"] == 3
    assert call["data"].model_dump(exclude_unset=True) == {"status": PackageStatus.PUBLISHED}


def test_bad_package_id_is_422_package_id(client: TestClient, package_service: Mock) -> None:
    response = client.get("/api/packages/2147483648")

    assert response.status_code == 422
    assert set(response.json()["fieldErrors"]) == {"packageId"}
    package_service.get.assert_not_called()
