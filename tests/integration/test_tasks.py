"""Tasks, task reports and the planning board through the whole stack and a real SQLite database."""

from __future__ import annotations

from collections.abc import Generator
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.database.session_factory import ISessionFactory
from app.users.models.user import User, UserRole
from app.utils.clock import IClock
from app.utils.di import add_to_di_container, get_from_di_container, remove_from_di_container
from tests.integration.conftest import team_headers
from tests.utils import FixedClock

pytestmark = pytest.mark.integration

TODAY = date(2026, 6, 1)  # frozen "today" in Europe/Podgorica: requests need later dates
EVENT_WEEK = {"from": "2026-09-07", "to": "2026-09-13"}  # holds the task and the D-DAY (12 Sep)
NOT_FOUND = {"detail": "Task not found", "code": "task_not_found"}


@pytest.fixture(autouse=True)
def frozen_clock() -> Generator[None]:
    add_to_di_container(IClock, FixedClock(TODAY))
    yield
    remove_from_di_container(IClock)


@pytest.fixture
def other_staff_headers(client: TestClient) -> dict[str, str]:
    return team_headers(client, "jovana@example.com", UserRole.STAFF)


def user_id(client: TestClient, headers: dict[str, str]) -> int:
    return int(client.get("/api/auth/me", headers=headers).json()["id"])


def send_request(client: TestClient, headers: dict[str, str] | None = None) -> int:
    body = {
        "eventType": "WEDDING",
        "eventDate": "2026-09-12",
        "preferredMeetingDate": "2026-07-01",
        "preferredMeetingTime": "10:30",
        "guestCount": 80,
        "location": "Budva",
        "contactName": "Ana Petrović",
        "contactEmail": "ana@example.com",
        "contactPhone": "+382 67 123 456",
        "privacyConsent": True,
    }
    response = client.post("/api/requests", json=body, headers=headers or {})
    assert response.status_code == 201, response.text
    return int(response.json()["id"])


def set_request_status(
    client: TestClient, headers: dict[str, str], request_id: int, status: str, note: str = ""
) -> None:
    response = client.patch(
        f"/api/requests/{request_id}/status",
        json={"status": status, "organizerNote": note},
        headers=headers,
    )
    assert response.status_code == 200, response.text


def task_body(request_id: int, assignee_id: int, **overrides: Any) -> dict[str, Any]:
    # The full TaskInput the frontend form sends.
    body: dict[str, Any] = {
        "requestId": request_id,
        "title": "Flower arrangements",
        "description": "Pick up peonies from the florist.",
        "date": "2026-09-11",
        "startTime": "09:30",
        "durationHours": 2.5,
        "assigneeId": assignee_id,
        "status": "TODO",
        "notes": "",
    }
    body.update(overrides)
    return body


def create_task(
    client: TestClient,
    organizer_headers: dict[str, str],
    request_id: int,
    assignee_id: int,
    **overrides: Any,
) -> dict[str, Any]:
    response = client.post(
        "/api/tasks",
        json=task_body(request_id, assignee_id, **overrides),
        headers=organizer_headers,
    )
    assert response.status_code == 201, response.text
    task: dict[str, Any] = response.json()
    return task


def write_report(
    client: TestClient, headers: dict[str, str], task_id: int, body: str = "Done, all fresh."
) -> Any:
    return client.post(f"/api/tasks/{task_id}/reports", json={"body": body}, headers=headers)


@pytest.fixture
def request_id(client: TestClient, auth_headers: dict[str, str]) -> int:
    return send_request(client, auth_headers)


# --- the demo workflow -----------------------------------------------------------------------------


def test_the_whole_task_and_report_workflow(
    client: TestClient,
    auth_headers: dict[str, str],
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    other_staff_headers: dict[str, str],
) -> None:
    # 1. A client sends a request; the organizer reviews and accepts it.
    request_id = send_request(client, auth_headers)
    set_request_status(client, organizer_headers, request_id, "IN_REVIEW")
    set_request_status(client, organizer_headers, request_id, "ACCEPTED")

    # 2. The task form offers the request and both staff members.
    options = client.get("/api/planning/options", headers=organizer_headers).json()
    assert [r["id"] for r in options["requests"]] == [request_id]
    assert options["requests"][0]["label"] == "Wedding (custom)"
    staff_id = user_id(client, staff_headers)
    assert {e["name"] for e in options["employees"]} == {"stefan", "jovana"}

    # 3. The organizer assigns a task to one staff member.
    task = create_task(client, organizer_headers, request_id, staff_id)
    assert task["status"] == "TODO"
    assert task["assigneeName"] == "stefan"
    assert (task["clientName"], task["eventDate"], task["requestStatus"]) == (
        "Ana Petrović",
        "2026-09-12",
        "ACCEPTED",
    )
    assert task["durationHours"] == 2.5  # a JSON number
    assert task["clientContactId"] is None
    assert not {"contactEmail", "contactPhone", "budget"} & task.keys()  # no contact data for staff

    # 4. The staff member sees it on their board with the event's D-DAY; the other one sees nothing.
    board = client.get("/api/planning", params=EVENT_WEEK, headers=staff_headers).json()
    assert [t["id"] for t in board["tasks"]] == [task["id"]]
    assert [(m["kind"], m["tentative"]) for m in board["markers"]] == [("D_DAY", False)]
    other = client.get("/api/planning", params=EVENT_WEEK, headers=other_staff_headers).json()
    assert other == {"tasks": [], "markers": []}
    assert client.get(f"/api/tasks/{task['id']}", headers=other_staff_headers).json() == NOT_FOUND

    # 5. The staff member works on it and finishes it.
    for status in ("IN_PROGRESS", "DONE"):
        response = client.patch(
            f"/api/tasks/{task['id']}/status", json={"status": status}, headers=staff_headers
        )
        assert (response.status_code, response.json()["status"]) == (200, status)

    # 6. They write a report; the author comes from the token, never the body.
    response = client.post(
        f"/api/tasks/{task['id']}/reports",
        json={"body": "  Delivered 40 peonies, the venue signed off.  ", "authorId": 999},
        headers=staff_headers,
    )
    assert response.status_code == 201, response.text
    report = response.json()
    assert (report["authorId"], report["authorName"], report["taskId"]) == (
        staff_id,
        "stefan",
        task["id"],
    )
    assert report["title"] == "Task report: Flower arrangements"
    assert report["body"] == "Delivered 40 peonies, the venue signed off."

    # 7. The organizer reads the report and sees the task done on the board (persisted).
    reports = client.get(f"/api/tasks/{task['id']}/reports", headers=organizer_headers).json()
    assert [r["id"] for r in reports] == [report["id"]]
    board = client.get("/api/planning", params=EVENT_WEEK, headers=organizer_headers).json()
    assert [(t["id"], t["status"]) for t in board["tasks"]] == [(task["id"], "DONE")]


# --- permissions -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("post", "/api/tasks", None),  # a valid body, built below
        ("patch", "/api/tasks/{id}", {"title": "Changed"}),
        ("delete", "/api/tasks/{id}", None),
    ],
)
def test_task_management_is_organizer_only_for_every_id(
    client: TestClient,
    auth_headers: dict[str, str],
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    request_id: int,
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    staff_id = user_id(client, staff_headers)
    task = create_task(client, organizer_headers, request_id, staff_id)
    if method == "post":
        body = task_body(request_id, staff_id)  # a valid request, so the role check answers
    forbidden = {"detail": "Only organizers can do this", "code": "organizer_only"}
    # The role is checked before the lookup: the same 403 for the staff member's own task, an unknown
    # id and a client.
    for headers in (staff_headers, auth_headers):
        for task_id in (task["id"], 999_999):
            response = client.request(method, path.format(id=task_id), json=body, headers=headers)
            assert (response.status_code, response.json()) == (403, forbidden)


def test_a_client_cannot_use_the_planning_routes(
    client: TestClient,
    auth_headers: dict[str, str],
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    request_id: int,
) -> None:
    task_id = create_task(client, organizer_headers, request_id, user_id(client, staff_headers))[
        "id"
    ]
    role_not_allowed = {"detail": "Your role cannot do this", "code": "role_not_allowed"}
    for method, path, body in [
        ("get", "/api/planning?from=2026-09-07&to=2026-09-13", None),
        ("get", f"/api/tasks/{task_id}", None),
        ("patch", f"/api/tasks/{task_id}/status", {"status": "DONE"}),
        ("get", f"/api/tasks/{task_id}/reports", None),
    ]:
        response = client.request(method, path, json=body, headers=auth_headers)
        assert (response.status_code, response.json()) == (403, role_not_allowed), path

    options = client.get("/api/planning/options", headers=auth_headers)
    assert (options.status_code, options.json()["code"]) == (403, "organizer_only")
    report = write_report(client, auth_headers, task_id)
    assert (report.status_code, report.json()["code"]) == (403, "staff_only")


def test_another_staff_members_task_does_not_exist_for_them(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    other_staff_headers: dict[str, str],
    request_id: int,
) -> None:
    task_id = create_task(client, organizer_headers, request_id, user_id(client, staff_headers))[
        "id"
    ]
    write_report(client, staff_headers, task_id)

    for method, path, body in [
        ("get", f"/api/tasks/{task_id}", None),
        ("patch", f"/api/tasks/{task_id}/status", {"status": "DONE"}),
        ("get", f"/api/tasks/{task_id}/reports", None),
        ("post", f"/api/tasks/{task_id}/reports", {"body": "Not my task"}),
    ]:
        response = client.request(method, path, json=body, headers=other_staff_headers)
        assert (response.status_code, response.json()) == (404, NOT_FOUND), path

    # Nothing changed: still TODO, still one report.
    task = client.get(f"/api/tasks/{task_id}", headers=organizer_headers).json()
    assert task["status"] == "TODO"
    reports = client.get(f"/api/tasks/{task_id}/reports", headers=organizer_headers).json()
    assert len(reports) == 1


def test_only_the_assigned_staff_member_writes_reports(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    request_id: int,
) -> None:
    task_id = create_task(client, organizer_headers, request_id, user_id(client, staff_headers))[
        "id"
    ]

    response = write_report(client, organizer_headers, task_id)

    assert (response.status_code, response.json()) == (
        403,
        {"detail": "Only staff members can do this", "code": "staff_only"},
    )


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/planning?from=2026-09-07&to=2026-09-13"),
        ("get", "/api/planning/options"),
        ("post", "/api/tasks"),
        ("get", "/api/tasks/1"),
        ("patch", "/api/tasks/1"),
        ("delete", "/api/tasks/1"),
        ("patch", "/api/tasks/1/status"),
        ("get", "/api/tasks/1/reports"),
        ("post", "/api/tasks/1/reports"),
    ],
)
def test_every_route_needs_a_token(client: TestClient, method: str, path: str) -> None:
    response = client.request(method, path)

    assert (response.status_code, response.json()["code"]) == (401, "not_authenticated")


def test_a_bad_token_is_401(client: TestClient) -> None:
    response = client.get("/api/planning/options", headers={"Authorization": "Bearer nope"})

    assert (response.status_code, response.json()["code"]) == (401, "invalid_token")


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("get", "/api/tasks/999", None),
        ("patch", "/api/tasks/999", {"title": "Changed"}),
        ("delete", "/api/tasks/999", None),
        ("patch", "/api/tasks/999/status", {"status": "DONE"}),
        ("get", "/api/tasks/999/reports", None),
    ],
)
def test_unknown_task_is_404_for_the_organizer(
    client: TestClient,
    organizer_headers: dict[str, str],
    method: str,
    path: str,
    body: dict[str, str] | None,
) -> None:
    response = client.request(method, path, json=body, headers=organizer_headers)

    assert (response.status_code, response.json()) == (404, NOT_FOUND)


# --- edit, reassign, delete ------------------------------------------------------------------------


def test_the_organizer_edits_and_reassigns_a_task(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    other_staff_headers: dict[str, str],
    request_id: int,
) -> None:
    task = create_task(client, organizer_headers, request_id, user_id(client, staff_headers))
    other_id = user_id(client, other_staff_headers)

    response = client.patch(
        f"/api/tasks/{task['id']}",
        json=task_body(
            request_id, other_id, title="  Table plan  ", date="2026-09-12", startTime=None
        ),
        headers=organizer_headers,
    )

    assert response.status_code == 200, response.text
    edited = response.json()
    assert (edited["title"], edited["date"], edited["startTime"]) == (
        "Table plan",
        "2026-09-12",
        None,
    )
    assert (edited["assigneeId"], edited["assigneeName"]) == (other_id, "jovana")
    assert edited["updatedAt"] >= task["updatedAt"]
    # The new assignee has it now; the previous one no longer does.
    assert client.get(f"/api/tasks/{task['id']}", headers=other_staff_headers).status_code == 200
    assert client.get(f"/api/tasks/{task['id']}", headers=staff_headers).status_code == 404


def test_a_partial_patch_keeps_the_other_fields(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    request_id: int,
) -> None:
    task = create_task(client, organizer_headers, request_id, user_id(client, staff_headers))

    response = client.patch(
        f"/api/tasks/{task['id']}", json={"notes": "Bring a ladder"}, headers=organizer_headers
    )

    edited = response.json()
    assert (edited["notes"], edited["title"], edited["startTime"]) == (
        "Bring a ladder",
        "Flower arrangements",
        "09:30",
    )


def test_an_edit_keeps_an_assignee_who_is_no_longer_staff(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    request_id: int,
) -> None:
    staff_id = user_id(client, staff_headers)
    task = create_task(client, organizer_headers, request_id, staff_id)
    # No route changes a role; an administrator would, so the test does it in the database.
    with get_from_di_container(ISessionFactory)() as session:
        session.execute(update(User).where(User.id == staff_id).values(role=UserRole.CLIENT))
        session.commit()

    # The frontend sends the whole form: the unchanged assignee is not re-checked...
    same = client.patch(
        f"/api/tasks/{task['id']}",
        json=task_body(request_id, staff_id, title="Updated"),
        headers=organizer_headers,
    )
    assert (same.status_code, same.json()["title"]) == (200, "Updated")
    # ...but giving a new task to them is refused.
    new = client.post("/api/tasks", json=task_body(request_id, staff_id), headers=organizer_headers)
    assert set(new.json()["fieldErrors"]) == {"assigneeId"}


def test_explicit_null_on_a_required_field_is_422(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    request_id: int,
) -> None:
    task = create_task(client, organizer_headers, request_id, user_id(client, staff_headers))

    response = client.patch(
        f"/api/tasks/{task['id']}",
        json={"title": None, "assigneeId": None, "durationHours": None},
        headers=organizer_headers,
    )

    assert response.status_code == 422
    assert set(response.json()["fieldErrors"]) == {"title", "assigneeId", "durationHours"}


def test_a_task_without_reports_can_be_deleted(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    request_id: int,
) -> None:
    task_id = create_task(client, organizer_headers, request_id, user_id(client, staff_headers))[
        "id"
    ]

    response = client.delete(f"/api/tasks/{task_id}", headers=organizer_headers)

    assert (response.status_code, response.content) == (204, b"")
    assert client.get(f"/api/tasks/{task_id}", headers=organizer_headers).status_code == 404


def test_a_task_with_reports_cannot_be_deleted(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    request_id: int,
) -> None:
    task_id = create_task(client, organizer_headers, request_id, user_id(client, staff_headers))[
        "id"
    ]
    assert write_report(client, staff_headers, task_id).status_code == 201

    response = client.delete(f"/api/tasks/{task_id}", headers=organizer_headers)

    assert (response.status_code, response.json()) == (
        409,
        {"detail": "This task has reports and cannot be deleted", "code": "task_has_reports"},
    )
    # The task and its report are both still there (the failed delete was rolled back).
    assert client.get(f"/api/tasks/{task_id}", headers=organizer_headers).status_code == 200
    reports = client.get(f"/api/tasks/{task_id}/reports", headers=organizer_headers).json()
    assert len(reports) == 1


def test_reports_are_listed_newest_first(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    request_id: int,
) -> None:
    task_id = create_task(client, organizer_headers, request_id, user_id(client, staff_headers))[
        "id"
    ]
    first = write_report(client, staff_headers, task_id, "Ordered the flowers.").json()
    second = write_report(client, staff_headers, task_id, "Flowers delivered.").json()

    reports = client.get(f"/api/tasks/{task_id}/reports", headers=staff_headers).json()

    assert [r["id"] for r in reports] == [second["id"], first["id"]]


# --- a request rejected after its tasks were created -----------------------------------------------


def test_rejecting_a_request_keeps_its_tasks_and_reports(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    request_id: int,
) -> None:
    staff_id = user_id(client, staff_headers)
    task = create_task(client, organizer_headers, request_id, staff_id)
    assert write_report(client, staff_headers, task["id"]).status_code == 201

    set_request_status(client, organizer_headers, request_id, "REJECTED", "Fully booked")

    # Nothing is deleted: the task shows the rejection and keeps its report.
    kept = client.get(f"/api/tasks/{task['id']}", headers=staff_headers).json()
    assert kept["requestStatus"] == "REJECTED"
    reports = client.get(f"/api/tasks/{task['id']}/reports", headers=organizer_headers).json()
    assert len(reports) == 1
    board = client.get("/api/planning", params=EVENT_WEEK, headers=organizer_headers).json()
    assert [t["id"] for t in board["tasks"]] == [task["id"]]
    assert board["markers"] == []  # a rejected request has no D-DAY
    # Existing work can still be finished and edited; the request is no longer offered for new tasks.
    status = client.patch(
        f"/api/tasks/{task['id']}/status", json={"status": "DONE"}, headers=staff_headers
    )
    assert status.status_code == 200
    assert write_report(client, staff_headers, task["id"]).status_code == 201
    edit = client.patch(
        f"/api/tasks/{task['id']}",
        json=task_body(request_id, staff_id, title="Cancel the florist"),
        headers=organizer_headers,
    )
    assert edit.status_code == 200, edit.text
    options = client.get("/api/planning/options", headers=organizer_headers).json()
    assert options["requests"] == []
    # A new task, or moving another task onto it, is refused.
    new = client.post("/api/tasks", json=task_body(request_id, staff_id), headers=organizer_headers)
    assert (new.status_code, set(new.json()["fieldErrors"])) == (422, {"requestId"})
    other_request = send_request(client)
    other_task = create_task(client, organizer_headers, other_request, staff_id)
    moved = client.patch(
        f"/api/tasks/{other_task['id']}", json={"requestId": request_id}, headers=organizer_headers
    )
    assert (moved.status_code, set(moved.json()["fieldErrors"])) == (422, {"requestId"})
    # And the task with reports still cannot be deleted.
    assert client.delete(f"/api/tasks/{task['id']}", headers=organizer_headers).status_code == 409


# --- validation ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"title": " x "}, "title"),
        ({"title": "x" * 121}, "title"),
        ({"durationHours": 0.25}, "durationHours"),
        ({"durationHours": 1.25}, "durationHours"),
        ({"durationHours": 24.5}, "durationHours"),
        ({"startTime": "9:30"}, "startTime"),
        ({"startTime": "24:00"}, "startTime"),
        ({"date": "2026-02-30"}, "date"),
        ({"status": "BLOCKED"}, "status"),
        ({"description": "x" * 2001}, "description"),
        ({"notes": "x" * 2001}, "notes"),
        ({"requestId": 0}, "requestId"),
        ({"assigneeId": 2_147_483_648}, "assigneeId"),
    ],
)
def test_invalid_task_fields_are_422(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    request_id: int,
    overrides: dict[str, Any],
    field: str,
) -> None:
    body = task_body(request_id, user_id(client, staff_headers), **overrides)

    response = client.post("/api/tasks", json=body, headers=organizer_headers)

    assert response.status_code == 422
    assert set(response.json()["fieldErrors"]) == {field}


def test_missing_required_task_fields_are_422(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    response = client.post("/api/tasks", json={}, headers=organizer_headers)

    assert set(response.json()["fieldErrors"]) == {
        "requestId",
        "title",
        "date",
        "durationHours",
        "assigneeId",
    }


def test_the_request_must_exist(
    client: TestClient, organizer_headers: dict[str, str], staff_headers: dict[str, str]
) -> None:
    body = task_body(999, user_id(client, staff_headers))

    response = client.post("/api/tasks", json=body, headers=organizer_headers)

    assert response.json() == {
        "detail": "Validation failed",
        "code": "validation_error",
        "fieldErrors": {"requestId": "Please choose an event request"},
    }


def test_only_staff_can_be_assigned(
    client: TestClient,
    auth_headers: dict[str, str],
    organizer_headers: dict[str, str],
    request_id: int,
) -> None:
    for headers in (auth_headers, organizer_headers):  # a client and an organizer
        body = task_body(request_id, user_id(client, headers))
        response = client.post("/api/tasks", json=body, headers=organizer_headers)
        assert (response.status_code, set(response.json()["fieldErrors"])) == (422, {"assigneeId"})
    unknown = client.post(
        "/api/tasks", json=task_body(request_id, 999_999), headers=organizer_headers
    )
    assert set(unknown.json()["fieldErrors"]) == {"assigneeId"}


@pytest.mark.parametrize("body", ["", " x ", "x" * 4001])
def test_invalid_report_body_is_422(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    request_id: int,
    body: str,
) -> None:
    task_id = create_task(client, organizer_headers, request_id, user_id(client, staff_headers))[
        "id"
    ]

    response = write_report(client, staff_headers, task_id, body)

    assert (response.status_code, set(response.json()["fieldErrors"])) == (422, {"body"})


def test_bad_task_id_is_422(client: TestClient, organizer_headers: dict[str, str]) -> None:
    for task_id in ("0", "2147483648", "abc"):
        response = client.get(f"/api/tasks/{task_id}", headers=organizer_headers)
        assert (response.status_code, set(response.json()["fieldErrors"])) == (422, {"taskId"})


# --- the planning board ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("params", "field"),
    [
        ({"from": "2026-09-13", "to": "2026-09-07"}, "to"),
        ({"from": "2026-09-01", "to": "2026-10-13"}, "to"),  # 43 days, both ends counted
        ({"to": "2026-09-07"}, "from"),
        ({"from": "2026-09-07"}, "to"),
        ({"from": "07.09.2026", "to": "2026-09-13"}, "from"),
    ],
)
def test_invalid_planning_range_is_422(
    client: TestClient, organizer_headers: dict[str, str], params: dict[str, str], field: str
) -> None:
    response = client.get("/api/planning", params=params, headers=organizer_headers)

    assert response.status_code == 422
    assert set(response.json()["fieldErrors"]) == {field}


def test_the_longest_allowed_range_is_42_days(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    params = {"from": "2026-09-01", "to": "2026-10-12"}  # both ends counted

    assert client.get("/api/planning", params=params, headers=organizer_headers).status_code == 200


def test_markers_follow_the_request_and_the_role(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    request_id: int,
) -> None:
    meeting_week = {"from": "2026-06-29", "to": "2026-07-05"}  # the preferred meeting, 1 July

    organizer = client.get("/api/planning", params=meeting_week, headers=organizer_headers).json()
    assert [(m["kind"], m["date"], m["tentative"]) for m in organizer["markers"]] == [
        ("MEETING", "2026-07-01", True)
    ]
    assert organizer["markers"][0]["title"] == "First meeting (preferred, 10:30) — Wedding (custom)"
    dday = client.get("/api/planning", params=EVENT_WEEK, headers=organizer_headers).json()
    assert [(m["key"], m["title"], m["tentative"]) for m in dday["markers"]] == [
        (f"dday-{request_id}", "D-DAY — Wedding (custom)", True)  # not accepted yet
    ]

    # Staff see no marker for an event they have no task for, and never meeting markers.
    assert client.get("/api/planning", params=EVENT_WEEK, headers=staff_headers).json() == {
        "tasks": [],
        "markers": [],
    }
    create_task(client, organizer_headers, request_id, user_id(client, staff_headers))
    staff_meetings = client.get("/api/planning", params=meeting_week, headers=staff_headers).json()
    assert staff_meetings["markers"] == []
    staff_week = client.get("/api/planning", params=EVENT_WEEK, headers=staff_headers).json()
    assert [m["kind"] for m in staff_week["markers"]] == ["D_DAY"]


def test_board_tasks_are_ordered_by_day_and_time(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    request_id: int,
) -> None:
    staff_id = user_id(client, staff_headers)
    untimed = create_task(client, organizer_headers, request_id, staff_id, startTime=None)
    late = create_task(client, organizer_headers, request_id, staff_id, startTime="15:00")
    early = create_task(client, organizer_headers, request_id, staff_id, startTime="08:00")
    next_day = create_task(client, organizer_headers, request_id, staff_id, date="2026-09-12")
    outside = create_task(client, organizer_headers, request_id, staff_id, date="2026-09-14")

    board = client.get("/api/planning", params=EVENT_WEEK, headers=organizer_headers).json()

    ids = [t["id"] for t in board["tasks"]]
    assert ids == [early["id"], late["id"], untimed["id"], next_day["id"]]
    assert outside["id"] not in ids
