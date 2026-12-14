"""API layer only: routing, auth, validation and what reaches the service. The services are mocks."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.auth.exceptions.auth import StaffOnlyException
from app.requests.models.event_request import PlanningColor, RequestStatus
from app.tasks.exceptions.task import TaskHasReportsException, TaskNotFoundException
from app.tasks.models.task import TaskStatus
from app.tasks.schemas.task import (
    PlanningOptionsSchema,
    PlanningWeekSchema,
    TaskReportResponseSchema,
    TaskResponseSchema,
)
from app.users.models.user import UserRole
from tests.utils import create_current_user

pytestmark = pytest.mark.unit

AUTH = {"Authorization": "Bearer token"}
STAMP = datetime(2026, 6, 1, 9, 30, tzinfo=UTC)
TASK = TaskResponseSchema.model_validate(
    {
        "id": 7,
        "request_id": 4,
        "title": "Flower arrangements",
        "description": "",
        "date": date(2026, 9, 11),
        "start_time": "09:30",
        "duration_hours": Decimal("2.5"),
        "assignee_id": 3,
        "assignee_name": "stefan",
        "status": TaskStatus.TODO,
        "notes": "",
        "color": PlanningColor.SAGE,
        "client_contact_id": None,
        "client_name": "Ana",
        "event_label": "Wedding (custom)",
        "event_date": date(2026, 9, 12),
        "request_status": RequestStatus.ACCEPTED,
        "created_at": STAMP,
        "updated_at": STAMP,
    }
)
REPORT = TaskReportResponseSchema.model_validate(
    {
        "id": 1,
        "task_id": 7,
        "title": "Task report: Flower arrangements",
        "body": "Done",
        "author_id": 3,
        "author_name": "stefan",
        "created_at": STAMP,
        "attachments": [],
    }
)
VALID_BODY = {
    "requestId": 4,
    "title": "Flower arrangements",
    "date": "2026-09-11",
    "durationHours": 2.5,
    "assigneeId": 3,
}


def test_create_passes_the_body_and_returns_201_camel_case(
    client: TestClient, task_service: Mock, auth_service: Mock
) -> None:
    auth_service.get_current_user.return_value = create_current_user(2, role=UserRole.ORGANIZER)
    task_service.create.return_value = TASK

    response = client.post("/api/tasks", json=VALID_BODY, headers=AUTH)

    assert response.status_code == 201
    body = response.json()
    assert (body["durationHours"], body["assigneeName"], body["eventDate"]) == (
        2.5,
        "stefan",
        "2026-09-12",
    )
    call = task_service.create.call_args.kwargs
    assert call["current_user"].id == 2
    assert (call["data"].status, call["data"].start_time, call["data"].notes) == (
        TaskStatus.TODO,
        None,
        "",
    )


def test_invalid_create_body_never_reaches_the_service(
    client: TestClient, task_service: Mock
) -> None:
    response = client.post(
        "/api/tasks",
        json={**VALID_BODY, "durationHours": 1.25, "startTime": "9:30", "title": "x"},
        headers=AUTH,
    )

    assert response.status_code == 422
    assert set(response.json()["fieldErrors"]) == {"durationHours", "startTime", "title"}
    task_service.create.assert_not_called()


def test_patch_passes_only_the_sent_fields(client: TestClient, task_service: Mock) -> None:
    task_service.update.return_value = TASK

    response = client.patch(
        "/api/tasks/7", json={"title": " Table plan ", "startTime": None}, headers=AUTH
    )

    assert response.status_code == 200
    call = task_service.update.call_args.kwargs
    assert call["task_id"] == 7
    assert call["data"].model_dump(exclude_unset=True) == {
        "title": "Table plan",
        "start_time": None,
    }


def test_delete_is_204_and_a_task_with_reports_is_409(
    client: TestClient, task_service: Mock
) -> None:
    assert client.delete("/api/tasks/7", headers=AUTH).status_code == 204

    task_service.delete.side_effect = TaskHasReportsException()
    response = client.delete("/api/tasks/7", headers=AUTH)

    assert (response.status_code, response.json()["code"]) == (409, "task_has_reports")


def test_status_update_passes_the_status(client: TestClient, task_service: Mock) -> None:
    task_service.set_status.return_value = TASK

    response = client.patch("/api/tasks/7/status", json={"status": "IN_PROGRESS"}, headers=AUTH)

    assert response.status_code == 200
    assert task_service.set_status.call_args.kwargs["data"].status == TaskStatus.IN_PROGRESS


def test_unknown_status_is_422(client: TestClient, task_service: Mock) -> None:
    response = client.patch("/api/tasks/7/status", json={"status": "BLOCKED"}, headers=AUTH)

    assert set(response.json()["fieldErrors"]) == {"status"}
    task_service.set_status.assert_not_called()


def test_get_unknown_task_is_404(client: TestClient, task_service: Mock) -> None:
    task_service.get.side_effect = TaskNotFoundException()

    response = client.get("/api/tasks/9", headers=AUTH)

    assert (response.status_code, response.json()) == (
        404,
        {"detail": "Task not found", "code": "task_not_found"},
    )


def test_report_is_201_and_the_body_is_trimmed(client: TestClient, task_service: Mock) -> None:
    task_service.add_report.return_value = REPORT

    response = client.post(
        "/api/tasks/7/reports", json={"body": "  Done  ", "authorId": 99}, headers=AUTH
    )

    assert response.status_code == 201
    assert response.json()["authorName"] == "stefan"
    assert task_service.add_report.call_args.kwargs["data"].body == "Done"


def test_report_by_a_non_staff_user_passes_the_403(client: TestClient, task_service: Mock) -> None:
    task_service.add_report.side_effect = StaffOnlyException()

    response = client.post("/api/tasks/7/reports", json={"body": "Done"}, headers=AUTH)

    assert response.json() == {"detail": "Only staff members can do this", "code": "staff_only"}


def test_reports_list_is_a_plain_array(client: TestClient, task_service: Mock) -> None:
    task_service.list_reports.return_value = [REPORT]

    response = client.get("/api/tasks/7/reports", headers=AUTH)

    assert [r["taskId"] for r in response.json()] == [7]


def test_planning_passes_the_range(client: TestClient, planning_service: Mock) -> None:
    planning_service.week.return_value = PlanningWeekSchema(tasks=[TASK], markers=[])

    response = client.get("/api/planning?from=2026-09-07&to=2026-09-13", headers=AUTH)

    assert response.status_code == 200
    assert response.json()["tasks"][0]["clientName"] == "Ana"
    call = planning_service.week.call_args.kwargs
    assert (call["start"], call["end"]) == (date(2026, 9, 7), date(2026, 9, 13))


def test_planning_options(client: TestClient, planning_service: Mock) -> None:
    planning_service.options.return_value = PlanningOptionsSchema(requests=[], employees=[])

    response = client.get("/api/planning/options", headers=AUTH)

    assert response.json() == {"requests": [], "employees": []}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/planning?from=2026-09-07&to=2026-09-13"),
        ("get", "/api/planning/options"),
        ("post", "/api/tasks"),
        ("get", "/api/tasks/7"),
        ("patch", "/api/tasks/7"),
        ("delete", "/api/tasks/7"),
        ("patch", "/api/tasks/7/status"),
        ("get", "/api/tasks/7/reports"),
        ("post", "/api/tasks/7/reports"),
    ],
)
def test_every_route_without_a_token_is_401(
    client: TestClient, task_service: Mock, planning_service: Mock, method: str, path: str
) -> None:
    response = client.request(method, path, json=VALID_BODY)

    assert (response.status_code, response.json()["code"]) == (401, "not_authenticated")
    assert task_service.method_calls == []
    assert planning_service.method_calls == []


def test_bad_task_id_is_422(client: TestClient, task_service: Mock) -> None:
    response = client.get("/api/tasks/0", headers=AUTH)

    assert set(response.json()["fieldErrors"]) == {"taskId"}
    task_service.get.assert_not_called()
