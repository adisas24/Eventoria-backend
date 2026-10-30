"""API layer only: routing, auth, validation and what reaches the service. The service is a mock."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.auth.exceptions.auth import ClientOnlyException, RoleNotAllowedException
from app.packages.models.event_package import EventType
from app.requests.exceptions.event_request import (
    InvalidStatusTransitionException,
    RequestNotFoundException,
)
from app.requests.models.event_request import PlanningColor, RequestStatus
from app.requests.schemas.event_request import (
    EventRequestOrganizerResponseSchema,
    EventRequestResponseSchema,
    NotificationSchema,
)
from app.users.models.user import UserRole
from app.utils.pagination import Page
from tests.utils import create_current_user

pytestmark = pytest.mark.unit

AUTH = {"Authorization": "Bearer token"}
STAMP = datetime(2026, 6, 1, 9, 30, tzinfo=UTC)
FIELDS = {
    "id": 4,
    "client_id": None,
    "package_id": None,
    "event_type": EventType.WEDDING,
    "event_date": date(2026, 9, 12),
    "preferred_meeting_date": date(2026, 7, 1),
    "preferred_meeting_time": "10:30",
    "guest_count": 80,
    "location": "Budva",
    "budget": Decimal("12000.50"),
    "contact_name": "Ana",
    "contact_email": "ana@example.com",
    "contact_phone": "+382 67 123 456",
    "message": "",
    "privacy_consent": True,
    "status": RequestStatus.PENDING,
    "organizer_note": None,
    "status_changed_at": STAMP,
    "created_at": STAMP,
    "updated_at": STAMP,
    "package": None,
    "notification": NotificationSchema(),
}
SENDER = EventRequestResponseSchema.model_validate(FIELDS)
ORGANIZER = EventRequestOrganizerResponseSchema.model_validate(
    {
        **FIELDS,
        "client": None,
        "client_contact_id": None,
        "planning_color": PlanningColor.SAGE,
        "seen_by_organizer_at": None,
    }
)
VALID_BODY = {
    "eventType": "WEDDING",
    "eventDate": "2026-09-12",
    "preferredMeetingDate": "2026-07-01",
    "preferredMeetingTime": "10:30",
    "guestCount": 80,
    "location": "Budva",
    "contactName": "Ana",
    "contactEmail": "ana@example.com",
    "contactPhone": "+382 67 123 456",
    "privacyConsent": True,
}


def test_guest_create_passes_no_user_and_returns_201_camel_case(
    client: TestClient, request_service: Mock
) -> None:
    request_service.create.return_value = SENDER

    response = client.post("/api/requests", json=VALID_BODY)

    assert response.status_code == 201
    body = response.json()
    assert body["eventDate"] == "2026-09-12"
    assert body["budget"] == 12000.5  # a JSON number
    assert body["notification"] == {"email": "NOT_CONFIGURED"}
    assert "planningColor" not in body
    call = request_service.create.call_args.kwargs
    assert call["current_user"] is None
    assert call["data"].guest_count == 80


def test_create_by_the_team_passes_the_service_403(
    client: TestClient, request_service: Mock
) -> None:
    request_service.create.side_effect = ClientOnlyException()

    response = client.post("/api/requests", json=VALID_BODY, headers=AUTH)

    assert response.status_code == 403
    assert response.json() == {"detail": "Only clients can do this", "code": "client_only"}


def test_invalid_create_body_never_reaches_the_service(
    client: TestClient, request_service: Mock
) -> None:
    response = client.post(
        "/api/requests",
        json={**VALID_BODY, "privacyConsent": False, "preferredMeetingDate": "2026-09-12"},
    )

    assert response.status_code == 422
    assert set(response.json()["fieldErrors"]) == {"privacyConsent", "preferredMeetingDate"}
    request_service.create.assert_not_called()


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/requests"),
        ("get", "/api/requests/1"),
        ("patch", "/api/requests/1/status"),
        ("patch", "/api/requests/1/color"),
        ("post", "/api/requests/1/seen"),
    ],
)
def test_reads_and_management_without_a_token_are_401(
    client: TestClient, request_service: Mock, method: str, path: str
) -> None:
    response = client.request(method, path, json={"status": "IN_REVIEW", "color": None})

    assert (response.status_code, response.json()["code"]) == (401, "not_authenticated")
    assert request_service.method_calls == []


def test_list_passes_filters_and_keeps_organizer_fields(
    client: TestClient, request_service: Mock, auth_service: Mock
) -> None:
    auth_service.get_current_user.return_value = create_current_user(2, role=UserRole.ORGANIZER)
    request_service.list.return_value = Page(total=1, items=[ORGANIZER], pages=1)

    response = client.get(
        "/api/requests?status=PENDING&eventType=WEDDING&packageId=3&search=ana", headers=AUTH
    )

    assert response.status_code == 200
    assert response.json()["items"][0]["planningColor"] == "SAGE"
    filters = request_service.list.call_args.kwargs["filters"]
    assert (filters.status, filters.event_type, filters.package_id, filters.search) == (
        RequestStatus.PENDING,
        EventType.WEDDING,
        3,
        "ana",
    )


def test_staff_role_not_allowed_is_passed_through(
    client: TestClient, request_service: Mock
) -> None:
    request_service.list.side_effect = RoleNotAllowedException()

    response = client.get("/api/requests", headers=AUTH)

    assert response.json() == {"detail": "Your role cannot do this", "code": "role_not_allowed"}


def test_get_unknown_request_is_404(client: TestClient, request_service: Mock) -> None:
    request_service.get.side_effect = RequestNotFoundException()

    response = client.get("/api/requests/9", headers=AUTH)

    assert response.status_code == 404
    assert response.json() == {"detail": "Request not found", "code": "request_not_found"}
    assert request_service.get.call_args.kwargs["request_id"] == 9


def test_status_update_passes_status_and_note(client: TestClient, request_service: Mock) -> None:
    request_service.update_status.return_value = ORGANIZER

    response = client.patch(
        "/api/requests/4/status",
        json={"status": "REJECTED", "organizerNote": "  Fully booked  "},
        headers=AUTH,
    )

    assert response.status_code == 200
    data = request_service.update_status.call_args.kwargs["data"]
    assert (data.status, data.organizer_note) == (RequestStatus.REJECTED, "Fully booked")


def test_invalid_transition_is_409(client: TestClient, request_service: Mock) -> None:
    request_service.update_status.side_effect = InvalidStatusTransitionException(
        "ACCEPTED", "REJECTED"
    )

    response = client.patch("/api/requests/4/status", json={"status": "REJECTED"}, headers=AUTH)

    assert response.status_code == 409
    assert response.json()["code"] == "invalid_status_transition"


def test_color_needs_the_key_and_a_known_value(client: TestClient, request_service: Mock) -> None:
    missing = client.patch("/api/requests/4/color", json={}, headers=AUTH)
    unknown = client.patch("/api/requests/4/color", json={"color": "RED"}, headers=AUTH)

    assert set(missing.json()["fieldErrors"]) == {"color"}
    assert set(unknown.json()["fieldErrors"]) == {"color"}
    request_service.set_color.assert_not_called()


def test_bad_request_id_is_422(client: TestClient, request_service: Mock) -> None:
    response = client.post("/api/requests/2147483648/seen", headers=AUTH)

    assert response.status_code == 422
    assert set(response.json()["fieldErrors"]) == {"requestId"}
    request_service.mark_seen.assert_not_called()
