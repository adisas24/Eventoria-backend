"""Task report attachments: upload by the assigned staff member, private download, content validation."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Generator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.users.models.user import UserRole
from app.utils.clock import IClock
from app.utils.di import add_to_di_container, get_from_di_container, remove_from_di_container
from tests.integration.conftest import team_headers
from tests.integration.test_tasks import send_request, task_body, user_id
from tests.utils import FixedClock

pytestmark = pytest.mark.integration

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200
PDF = b"%PDF-1.4\n%test\n" + b"0" * 200


def docx(*extra: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", "<w:document/>")
        for name in extra:
            archive.writestr(name, "x")
    return buffer.getvalue()


DOCX = docx()


@pytest.fixture(autouse=True)
def frozen_clock() -> Generator[None]:
    add_to_di_container(IClock, FixedClock(date(2026, 6, 1)))
    yield
    remove_from_di_container(IClock)


@pytest.fixture(autouse=True)
def upload_dir(tmp_path: Path) -> Generator[Path]:
    previous = get_from_di_container(Settings)
    add_to_di_container(Settings, previous.model_copy(update={"UPLOAD_DIR": str(tmp_path)}))
    yield tmp_path
    add_to_di_container(Settings, previous)


@pytest.fixture
def setup(
    client: TestClient,
    auth_headers: dict[str, str],
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
) -> dict[str, Any]:
    request_id = send_request(client, auth_headers)
    task = client.post(
        "/api/tasks",
        json=task_body(request_id, user_id(client, staff_headers)),
        headers=organizer_headers,
    ).json()
    report = client.post(
        f"/api/tasks/{task['id']}/reports",
        json={"body": "Done, see photos."},
        headers=staff_headers,
    ).json()
    return {"task": task["id"], "report": report["id"], "request": request_id}


def upload(
    client: TestClient, headers: dict[str, str], ids: dict[str, Any], name: str, data: bytes
) -> Any:
    return client.post(
        f"/api/tasks/{ids['task']}/reports/{ids['report']}/attachments",
        files={"file": (name, data, "application/octet-stream")},
        headers=headers,
    )


def download_url(ids: dict[str, Any], attachment_id: int) -> str:
    return f"/api/tasks/{ids['task']}/reports/{ids['report']}/attachments/{attachment_id}"


def test_staff_attaches_a_photo_and_documents_and_the_organizer_downloads_them(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    setup: dict[str, Any],
    upload_dir: Path,
) -> None:
    files = [("arch.jpg", JPEG, "image/jpeg"), ("quote.pdf", PDF, "application/pdf")]
    files.append(
        (
            "plan.docx",
            DOCX,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    )
    created = []
    for name, data, content_type in files:
        response = upload(client, staff_headers, setup, name, data)
        assert response.status_code == 201, response.text
        body = response.json()
        assert (body["originalName"], body["contentType"], body["sizeBytes"]) == (
            name,
            content_type,
            len(data),
        )
        created.append(body)

    # Listed with the report, for the organizer, after a fresh read.
    reports = client.get(f"/api/tasks/{setup['task']}/reports", headers=organizer_headers).json()
    assert [a["originalName"] for a in reports[0]["attachments"]] == [
        "arch.jpg",
        "quote.pdf",
        "plan.docx",
    ]

    for attachment, (name, data, content_type) in zip(created, files, strict=True):
        response = client.get(download_url(setup, attachment["id"]), headers=organizer_headers)
        assert response.status_code == 200
        assert response.content == data
        assert response.headers["content-type"].startswith(content_type)
        assert name in response.headers["content-disposition"]
        assert response.headers["x-content-type-options"] == "nosniff"
    # The assignee can download too.
    own = client.get(download_url(setup, created[0]["id"]), headers=staff_headers)
    assert own.status_code == 200

    # Three files on disk under random server names, nothing else.
    stored = sorted(p.name for p in upload_dir.iterdir())
    assert len(stored) == 3
    assert all(len(name.split(".")[0]) == 32 for name in stored)
    assert not any(name in {"arch.jpg", "quote.pdf", "plan.docx"} for name in stored)


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("photo.jpg", b"just some text pretending to be a photo"),
        ("setup.exe", b"MZ\x90\x00" + b"\x00" * 100),
        ("macro.docx", docx("word/vbaProject.bin")),
        ("empty.pdf", b""),
        ("huge.jpg", JPEG + b"\x00" * (10 * 1024 * 1024)),
    ],
)
def test_unsupported_empty_or_oversized_files_are_rejected(
    client: TestClient,
    staff_headers: dict[str, str],
    setup: dict[str, Any],
    upload_dir: Path,
    name: str,
    data: bytes,
) -> None:
    response = upload(client, staff_headers, setup, name, data)

    assert response.status_code == 422
    assert set(response.json()["fieldErrors"]) == {"file"}
    assert list(upload_dir.iterdir()) == []  # nothing was written


def test_at_most_five_attachments_per_report(
    client: TestClient, staff_headers: dict[str, str], setup: dict[str, Any]
) -> None:
    for i in range(5):
        assert upload(client, staff_headers, setup, f"p{i}.jpg", JPEG).status_code == 201

    response = upload(client, staff_headers, setup, "p6.jpg", JPEG)

    assert (response.status_code, response.json()["code"]) == (409, "too_many_attachments")


def test_a_path_in_the_file_name_is_only_display_text(
    client: TestClient, staff_headers: dict[str, str], setup: dict[str, Any], upload_dir: Path
) -> None:
    response = upload(client, staff_headers, setup, "../../etc/passwd.jpg", JPEG)

    assert response.json()["originalName"] == "passwd.jpg"
    assert len(list(upload_dir.iterdir())) == 1  # inside the upload folder, under a server name


def test_only_the_assigned_staff_member_uploads_and_only_the_team_downloads(
    client: TestClient,
    auth_headers: dict[str, str],
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    setup: dict[str, Any],
) -> None:
    attachment = upload(client, staff_headers, setup, "arch.jpg", JPEG).json()
    other_staff = team_headers(client, "jovana@example.com", UserRole.STAFF)
    url = download_url(setup, attachment["id"])

    # Upload: organizer and client by role, another staff member as if the task did not exist.
    assert upload(client, organizer_headers, setup, "x.jpg", JPEG).json()["code"] == "staff_only"
    assert upload(client, auth_headers, setup, "x.jpg", JPEG).json()["code"] == "staff_only"
    assert upload(client, other_staff, setup, "x.jpg", JPEG).json()["code"] == "task_not_found"
    # Download: no token, a client, another staff member.
    assert client.get(url).status_code == 401
    assert client.get(url, headers=auth_headers).json()["code"] == "role_not_allowed"
    assert client.get(url, headers=other_staff).json()["code"] == "task_not_found"


def test_ids_must_belong_together(
    client: TestClient,
    organizer_headers: dict[str, str],
    staff_headers: dict[str, str],
    setup: dict[str, Any],
) -> None:
    attachment = upload(client, staff_headers, setup, "arch.jpg", JPEG).json()
    other_task = client.post(
        "/api/tasks",
        json=task_body(setup["request"], user_id(client, staff_headers), title="Second task"),
        headers=organizer_headers,
    ).json()
    wrong_task = {**setup, "task": other_task["id"]}

    assert (
        upload(client, staff_headers, wrong_task, "x.jpg", JPEG).json()["code"]
        == "report_not_found"
    )
    response = client.get(download_url(wrong_task, attachment["id"]), headers=organizer_headers)
    assert response.json()["code"] == "attachment_not_found"
    unknown = client.get(download_url(setup, 999_999), headers=organizer_headers)
    assert unknown.json()["code"] == "attachment_not_found"


def test_text_only_reports_still_work(
    client: TestClient, organizer_headers: dict[str, str], setup: dict[str, Any]
) -> None:
    reports = client.get(f"/api/tasks/{setup['task']}/reports", headers=organizer_headers).json()

    assert (reports[0]["body"], reports[0]["attachments"]) == ("Done, see photos.", [])
