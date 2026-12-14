"""EventRequest through the whole stack: API, service, repository and a real SQLite database."""

from __future__ import annotations

from collections.abc import Generator
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.database.session_factory import ISessionFactory
from app.requests.models.event_request import EventRequest
from app.utils.clock import IClock
from app.utils.di import add_to_di_container, get_from_di_container, remove_from_di_container
from tests.utils import FixedClock

pytestmark = pytest.mark.integration

TODAY = date(2026, 6, 1)  # frozen "today" in Europe/Podgorica
ORGANIZER_ONLY = {"client", "clientContactId", "planningColor", "seenByOrganizerAt"}


@pytest.fixture(autouse=True)
def frozen_clock() -> Generator[None]:
    add_to_di_container(IClock, FixedClock(TODAY))
    yield
    remove_from_di_container(IClock)


def make_package(client: TestClient, headers: dict[str, str], **overrides: Any) -> dict[str, Any]:
    body = {
        "title": "Garden Wedding",
        "summary": "An open-air ceremony among olive trees.",
        "eventType": "WEDDING",
        "minGuests": 50,
        "maxGuests": 150,
        "includedServices": [{"name": "Venue", "price": 1500}],
        "status": "PUBLISHED",
        **overrides,
    }
    response = client.post("/api/packages", json=body, headers=headers)
    assert response.status_code == 201, response.text
    package: dict[str, Any] = response.json()
    return package


def request_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "packageId": None,
        "eventType": "WEDDING",
        "eventDate": "2026-09-12",
        "preferredMeetingDate": "2026-07-01",
        "preferredMeetingTime": "10:30",
        "guestCount": 80,
        "location": "Budva",
        "budget": 12000.5,
        "contactName": "Ana Petrović",
        "contactEmail": "Ana@Example.com",
        "contactPhone": "+382 67 123 456",
        "message": "Sunset ceremony, please.",
        "privacyConsent": True,
    }
    body.update(overrides)
    return body


def send(client: TestClient, headers: dict[str, str] | None = None, **overrides: Any) -> Any:
    return client.post("/api/requests", json=request_body(**overrides), headers=headers or {})


@pytest.fixture
def package(client: TestClient, organizer_headers: dict[str, str]) -> dict[str, Any]:
    return make_package(client, organizer_headers)


# --- the demo flow ---------------------------------------------------------------------------------


def test_guest_request_is_saved_and_the_organizer_manages_it(
    client: TestClient, organizer_headers: dict[str, str], package: dict[str, Any]
) -> None:
    created = send(client, packageId=package["id"])
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "PENDING"
    assert body["clientId"] is None
    assert body["contactEmail"] == "ana@example.com"  # stored lowercase
    assert body["budget"] == 12000.5
    assert body["eventDate"] == "2026-09-12"
    assert body["package"] == {
        "id": package["id"],
        "title": "Garden Wedding",
        "eventType": "WEDDING",
        "coverImageUrl": None,
    }
    assert body["notification"] == {"email": "NOT_CONFIGURED"}
    assert body["statusChangedAt"] == body["createdAt"]
    for organizer_only in ("client", "clientContactId", "planningColor", "seenByOrganizerAt"):
        assert organizer_only not in body

    # The organizer sees it, unread, with the organizer-only fields.
    listing = client.get("/api/requests", headers=organizer_headers).json()
    assert listing["total"] == 1
    item = listing["items"][0]
    assert item["id"] == body["id"]
    assert (item["seenByOrganizerAt"], item["planningColor"], item["clientContactId"]) == (
        None,
        None,
        None,
    )
    assert item["client"] is None  # a guest request

    request_id = body["id"]
    seen = client.post(f"/api/requests/{request_id}/seen", headers=organizer_headers).json()
    assert seen["seenByOrganizerAt"] is not None
    again = client.post(f"/api/requests/{request_id}/seen", headers=organizer_headers).json()
    assert again["seenByOrganizerAt"] == seen["seenByOrganizerAt"]  # the first opening is kept

    colored = client.patch(
        f"/api/requests/{request_id}/color", json={"color": "SAGE"}, headers=organizer_headers
    )
    assert colored.json()["planningColor"] == "SAGE"

    reviewed = client.patch(
        f"/api/requests/{request_id}/status",
        json={"status": "IN_REVIEW"},
        headers=organizer_headers,
    )
    assert reviewed.status_code == 200
    # Each status change stamps statusChangedAt and updatedAt (SQL time, second resolution on SQLite).
    assert reviewed.json()["statusChangedAt"] >= reviewed.json()["createdAt"]
    assert reviewed.json()["updatedAt"] >= reviewed.json()["createdAt"]
    accepted = client.patch(
        f"/api/requests/{request_id}/status",
        json={"status": "ACCEPTED", "organizerNote": "Welcome aboard!"},
        headers=organizer_headers,
    )
    assert accepted.json()["status"] == "ACCEPTED"

    # Persisted: a fresh read shows every change.
    detail = client.get(f"/api/requests/{request_id}", headers=organizer_headers).json()
    assert (detail["status"], detail["organizerNote"], detail["planningColor"]) == (
        "ACCEPTED",
        "Welcome aboard!",
        "SAGE",
    )


def test_a_signed_in_client_request_is_theirs_and_only_theirs(
    client: TestClient,
    auth_headers: dict[str, str],
    other_auth_headers: dict[str, str],
) -> None:
    me = client.get("/api/auth/me", headers=auth_headers).json()
    mine = send(client, auth_headers, clientId=999).json()
    assert mine["clientId"] == me["id"]  # from the token, never the body
    theirs = send(client, other_auth_headers).json()
    guest = send(client).json()

    listing = client.get("/api/requests", headers=auth_headers).json()
    assert [r["id"] for r in listing["items"]] == [mine["id"]]
    detail = client.get(f"/api/requests/{mine['id']}", headers=auth_headers)
    assert detail.status_code == 200
    for view in (listing["items"][0], detail.json()):
        assert ORGANIZER_ONLY.isdisjoint(view)
        assert view["notification"] is None  # delivery state is organizer-only

    not_found = {"detail": "Request not found", "code": "request_not_found"}
    for other_id in (theirs["id"], guest["id"], 999_999):
        response = client.get(f"/api/requests/{other_id}", headers=auth_headers)
        assert (response.status_code, response.json()) == (404, not_found)


def test_the_organizer_sees_the_client_summary(
    client: TestClient, auth_headers: dict[str, str], organizer_headers: dict[str, str]
) -> None:
    me = client.get("/api/auth/me", headers=auth_headers).json()
    send(client, auth_headers)

    item = client.get("/api/requests", headers=organizer_headers).json()["items"][0]

    assert item["client"] == {
        "id": me["id"],
        "displayName": me["displayName"],
        "email": me["email"],
    }


# --- permissions ---------------------------------------------------------------------------------


@pytest.mark.parametrize("who", ["organizer", "staff"])
def test_the_team_cannot_send_requests(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    who: str,
) -> None:
    headers = organizer_headers if who == "organizer" else staff_headers

    response = send(client, headers)

    assert (response.status_code, response.json()["code"]) == (403, "client_only")


def test_staff_cannot_read_requests(client: TestClient, staff_headers: dict[str, str]) -> None:
    request_id = send(client).json()["id"]
    forbidden = {"detail": "Your role cannot do this", "code": "role_not_allowed"}

    for response in (
        client.get("/api/requests", headers=staff_headers),
        client.get(f"/api/requests/{request_id}", headers=staff_headers),
    ):
        assert (response.status_code, response.json()) == (403, forbidden)


@pytest.mark.parametrize("who", ["client", "staff"])
def test_only_the_organizer_manages_requests_403_for_every_id(
    client: TestClient,
    auth_headers: dict[str, str],
    staff_headers: dict[str, str],
    who: str,
) -> None:
    headers = auth_headers if who == "client" else staff_headers
    request_id = send(client, auth_headers).json()["id"]  # even the client's own request

    for target in (request_id, 999_999):
        for response in (
            client.patch(
                f"/api/requests/{target}/status", json={"status": "IN_REVIEW"}, headers=headers
            ),
            client.patch(f"/api/requests/{target}/color", json={"color": "SKY"}, headers=headers),
            client.post(f"/api/requests/{target}/seen", headers=headers),
        ):
            assert (response.status_code, response.json()["code"]) == (403, "organizer_only")


def test_reads_and_management_need_a_token(client: TestClient) -> None:
    for response in (
        client.get("/api/requests"),
        client.get("/api/requests/1"),
        client.patch("/api/requests/1/status", json={"status": "IN_REVIEW"}),
        client.patch("/api/requests/1/color", json={"color": None}),
        client.post("/api/requests/1/seen"),
    ):
        assert (response.status_code, response.json()["code"]) == (401, "not_authenticated")


def test_a_bad_token_on_create_is_401_not_a_guest(client: TestClient) -> None:
    response = send(client, {"Authorization": "Token x"})

    assert (response.status_code, response.json()["code"]) == (401, "invalid_token")


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("patch", "/api/requests/999/status", {"status": "IN_REVIEW"}),
        ("patch", "/api/requests/999/color", {"color": "SAGE"}),
        ("post", "/api/requests/999/seen", None),
    ],
)
def test_unknown_request_is_404_for_the_organizer(
    client: TestClient,
    organizer_headers: dict[str, str],
    method: str,
    path: str,
    body: dict[str, str] | None,
) -> None:
    response = client.request(method, path, json=body, headers=organizer_headers)

    assert (response.status_code, response.json()) == (
        404,
        {"detail": "Request not found", "code": "request_not_found"},
    )


# --- status flow ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "final"),
    [
        (["IN_REVIEW", "ACCEPTED"], "ACCEPTED"),
        (["REJECTED"], "REJECTED"),
        (["IN_REVIEW", "NEEDS_INFO", "IN_REVIEW", "REJECTED"], "REJECTED"),
    ],
)
def test_allowed_transitions(
    client: TestClient, organizer_headers: dict[str, str], path: list[str], final: str
) -> None:
    request_id = send(client).json()["id"]

    for status in path:
        response = client.patch(
            f"/api/requests/{request_id}/status",
            json={"status": status, "organizerNote": "Note for the client"},
            headers=organizer_headers,
        )
        assert response.status_code == 200, (status, response.text)
    stored = client.get(f"/api/requests/{request_id}", headers=organizer_headers).json()
    assert stored["status"] == final


@pytest.mark.parametrize(
    ("path", "wanted"),
    [
        ([], "ACCEPTED"),  # PENDING cannot be accepted directly
        ([], "NEEDS_INFO"),
        (["IN_REVIEW", "ACCEPTED"], "REJECTED"),  # final
        (["REJECTED"], "IN_REVIEW"),  # final
        ([], "PENDING"),
    ],
)
def test_other_transitions_are_409(
    client: TestClient, organizer_headers: dict[str, str], path: list[str], wanted: str
) -> None:
    request_id = send(client).json()["id"]
    for status in path:
        client.patch(
            f"/api/requests/{request_id}/status",
            json={"status": status, "organizerNote": "Note"},
            headers=organizer_headers,
        )

    response = client.patch(
        f"/api/requests/{request_id}/status",
        json={"status": wanted, "organizerNote": "Note"},
        headers=organizer_headers,
    )

    assert (response.status_code, response.json()["code"]) == (409, "invalid_status_transition")


@pytest.mark.parametrize("note", [None, "", "   "])
def test_rejecting_needs_a_note(
    client: TestClient, organizer_headers: dict[str, str], note: str | None
) -> None:
    request_id = send(client).json()["id"]

    response = client.patch(
        f"/api/requests/{request_id}/status",
        json={"status": "REJECTED", "organizerNote": note},
        headers=organizer_headers,
    )

    assert response.status_code == 422
    assert set(response.json()["fieldErrors"]) == {"organizerNote"}


# --- validation ----------------------------------------------------------------------------------


def test_draft_or_unknown_package_is_404_and_archived_is_409(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    draft = make_package(client, organizer_headers, title="Draft Party", status="DRAFT")
    archived = make_package(client, organizer_headers, title="Old Party", status="ARCHIVED")

    for package_id in (draft["id"], 999_999):
        response = send(client, packageId=package_id)
        assert (response.status_code, response.json()["code"]) == (404, "package_not_found")
    response = send(client, packageId=archived["id"])
    assert response.status_code == 409
    assert response.json()["code"] == "package_not_available"
    assert set(response.json()["fieldErrors"]) == {"packageId"}


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"eventType": "BIRTHDAY"}, "eventType"),  # must match the package
        ({"guestCount": 20}, "guestCount"),  # the package is for 50-150
        ({"guestCount": 151}, "guestCount"),
    ],
)
def test_package_rules_are_422(
    client: TestClient, package: dict[str, Any], overrides: dict[str, Any], field: str
) -> None:
    response = send(client, packageId=package["id"], **overrides)

    assert response.status_code == 422
    assert set(response.json()["fieldErrors"]) == {field}


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"eventDate": "2026-06-01", "preferredMeetingDate": "2026-05-20"}, "eventDate"),  # today
        ({"preferredMeetingDate": "2026-06-01"}, "preferredMeetingDate"),  # today
        ({"preferredMeetingDate": "2026-09-12"}, "preferredMeetingDate"),  # not before the event
        ({"privacyConsent": False}, "privacyConsent"),
        ({"contactPhone": "12ab"}, "contactPhone"),
        ({"contactEmail": "not-an-email"}, "contactEmail"),
        ({"contactName": "   "}, "contactName"),
        ({"location": "B"}, "location"),
        ({"guestCount": 0}, "guestCount"),
        ({"budget": 10000000.01}, "budget"),
        ({"budget": 1.234}, "budget"),
        ({"message": "x" * 2001}, "message"),
        ({"eventType": "PARTY"}, "eventType"),
        ({"eventDate": "12.09.2026"}, "eventDate"),
    ],
)
def test_invalid_request_is_422_with_the_field_key(
    client: TestClient, overrides: dict[str, Any], field: str
) -> None:
    response = send(client, **overrides)

    assert response.status_code == 422, response.text
    assert set(response.json()["fieldErrors"]) == {field}


def test_the_day_boundary_uses_the_injected_podgorica_clock(client: TestClient) -> None:
    # Tomorrow (Podgorica) is the first valid day for both dates.
    response = send(client, preferredMeetingDate="2026-06-02", eventDate="2026-06-03")

    assert response.status_code == 201, response.text


def test_list_filters_and_search(
    client: TestClient, organizer_headers: dict[str, str], package: dict[str, Any]
) -> None:
    with_package = send(client, packageId=package["id"]).json()
    birthday = send(client, eventType="BIRTHDAY", contactName="Marko", contactEmail="m@x.me").json()

    def ids(query: str) -> list[int]:
        items = client.get(f"/api/requests?{query}", headers=organizer_headers).json()["items"]
        return [item["id"] for item in items]

    assert ids("") == [birthday["id"], with_package["id"]]  # newest first
    assert ids("eventType=BIRTHDAY") == [birthday["id"]]
    assert ids(f"packageId={package['id']}") == [with_package["id"]]
    assert ids("status=PENDING") == [birthday["id"], with_package["id"]]
    assert ids("search=marko") == [birthday["id"]]
    assert ids("search=%25") == []  # % matches literally


def test_bad_request_id_is_422_request_id(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    response = client.get("/api/requests/abc", headers=organizer_headers)

    assert response.status_code == 422
    assert set(response.json()["fieldErrors"]) == {"requestId"}


# --- preferred first meeting time ------------------------------------------------------------------


def test_the_preferred_meeting_time_is_saved_for_package_and_custom_requests(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    package = make_package(client, organizer_headers)
    with_package = send(client, packageId=package["id"], preferredMeetingTime="09:00").json()
    custom = send(client, packageId=None, eventType="PRIVATE", preferredMeetingTime="15:30").json()

    assert (with_package["preferredMeetingTime"], custom["preferredMeetingTime"]) == (
        "09:00",
        "15:30",
    )
    detail = client.get(f"/api/requests/{custom['id']}", headers=organizer_headers).json()
    assert (detail["preferredMeetingDate"], detail["preferredMeetingTime"]) == (
        "2026-07-01",
        "15:30",
    )


@pytest.mark.parametrize("value", [None, "", "9:30", "24:00", "12:60", "noon"])
def test_a_missing_or_invalid_meeting_time_is_422(client: TestClient, value: str | None) -> None:
    response = send(client, preferredMeetingTime=value)

    assert response.status_code == 422
    assert set(response.json()["fieldErrors"]) == {"preferredMeetingTime"}


def test_a_request_from_before_the_time_existed_still_reads(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    created = send(client).json()
    # Older rows have no time; the API never sends one any more, so the test clears it directly.
    with get_from_di_container(ISessionFactory)() as session:
        session.execute(
            update(EventRequest)
            .where(EventRequest.id == created["id"])
            .values(preferred_meeting_time=None)
        )
        session.commit()

    detail = client.get(f"/api/requests/{created['id']}", headers=organizer_headers).json()
    assert (detail["preferredMeetingDate"], detail["preferredMeetingTime"]) == ("2026-07-01", None)
    board = client.get(
        "/api/planning",
        params={"from": "2026-06-29", "to": "2026-07-05"},
        headers=organizer_headers,
    ).json()
    assert [m["title"] for m in board["markers"]] == [
        "First meeting (preferred) — Wedding (custom)"
    ]
