"""Package photos: organizer upload, content validation, public only once a published package uses them."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.utils.di import add_to_di_container, get_from_di_container

pytestmark = pytest.mark.integration

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 200


@pytest.fixture(autouse=True)
def folders(tmp_path: Path) -> Generator[dict[str, Path]]:
    previous = get_from_di_container(Settings)
    dirs = {"images": tmp_path / "package-images", "uploads": tmp_path / "uploads"}
    add_to_di_container(
        Settings,
        previous.model_copy(
            update={"PACKAGE_IMAGE_DIR": str(dirs["images"]), "UPLOAD_DIR": str(dirs["uploads"])}
        ),
    )
    yield dirs
    add_to_di_container(Settings, previous)


def upload(client: TestClient, headers: dict[str, str], name: str, data: bytes) -> Any:
    return client.post(
        "/api/packages/images",
        files={"file": (name, data, "application/octet-stream")},
        headers=headers,
    )


def package_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "title": "Photo Test Package",
        "summary": "A package to test uploaded photos.",
        "eventType": "PRIVATE",
        "minGuests": 10,
        "maxGuests": 40,
        "includedServices": [{"name": "Venue", "price": 500}],
        "status": "PUBLISHED",
    }
    body.update(overrides)
    return body


def test_the_organizer_uploads_jpg_png_and_webp(
    client: TestClient, organizer_headers: dict[str, str], folders: dict[str, Path]
) -> None:
    urls = []
    for name, data, ext in (
        ("a.jpg", JPEG, "jpg"),
        ("b.png", PNG, "png"),
        ("c.webp", WEBP, "webp"),
    ):
        response = upload(client, organizer_headers, name, data)
        assert response.status_code == 201, response.text
        url = response.json()["url"]
        assert url.startswith("/api/package-images/")
        assert url.endswith(f".{ext}")
        urls.append(url)
    stored = sorted(p.name for p in folders["images"].iterdir())
    assert stored == sorted(u.rsplit("/", 1)[1] for u in urls)


def test_only_organizers_upload(
    client: TestClient, auth_headers: dict[str, str], staff_headers: dict[str, str]
) -> None:
    assert upload(client, staff_headers, "a.jpg", JPEG).json()["code"] == "organizer_only"
    assert upload(client, auth_headers, "a.jpg", JPEG).json()["code"] == "organizer_only"
    assert upload(client, {}, "a.jpg", JPEG).status_code == 401


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("photo.jpg", b"not really a photo"),
        ("doc.pdf", b"%PDF-1.4\n" + b"0" * 50),
        ("setup.exe", b"MZ\x90\x00" + b"\x00" * 50),
        ("empty.png", b""),
        ("huge.jpg", JPEG + b"\x00" * (5 * 1024 * 1024)),
    ],
)
def test_other_files_are_rejected(
    client: TestClient,
    organizer_headers: dict[str, str],
    folders: dict[str, Path],
    name: str,
    data: bytes,
) -> None:
    response = upload(client, organizer_headers, name, data)

    assert response.status_code == 422
    assert set(response.json()["fieldErrors"]) == {"file"}
    assert not folders["images"].exists() or list(folders["images"].iterdir()) == []


def test_a_photo_is_public_only_once_a_published_package_uses_it(
    client: TestClient, organizer_headers: dict[str, str], auth_headers: dict[str, str]
) -> None:
    cover = upload(client, organizer_headers, "cover.jpg", JPEG).json()["url"]
    gallery = upload(client, organizer_headers, "more.png", PNG).json()["url"]
    unsaved = upload(client, organizer_headers, "unsaved.webp", WEBP).json()["url"]

    # Not used by any package yet: the organizer sees it, nobody else does.
    assert client.get(cover).status_code == 404
    own = client.get(cover, headers=organizer_headers)
    assert (own.status_code, own.content) == (200, JPEG)
    assert own.headers["cache-control"] == "private, no-store"

    draft = client.post(
        "/api/packages",
        json=package_body(status="DRAFT", coverImageUrl=cover, galleryImageUrls=[gallery]),
        headers=organizer_headers,
    ).json()
    assert client.get(cover).status_code == 404  # a draft's photos stay hidden

    client.patch(
        f"/api/packages/{draft['id']}", json={"status": "PUBLISHED"}, headers=organizer_headers
    )
    for url, data in ((cover, JPEG), (gallery, PNG)):
        public = client.get(url)
        assert (public.status_code, public.content) == (200, data)
        assert public.headers["x-content-type-options"] == "nosniff"
    assert client.get(cover, headers=auth_headers).status_code == 200  # any visitor
    assert client.get(unsaved).status_code == 404  # still unused

    client.post(f"/api/packages/{draft['id']}/archive", headers=organizer_headers)
    assert client.get(cover).status_code == 404  # withdrawn again


def test_image_fields_accept_https_and_own_photos_only(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    own = upload(client, organizer_headers, "a.jpg", JPEG).json()["url"]
    ok = client.post(
        "/api/packages",
        json=package_body(coverImageUrl=own, galleryImageUrls=["https://example.com/a.jpg"]),
        headers=organizer_headers,
    )
    assert ok.status_code == 201, ok.text
    for bad in (
        "http://example.com/a.jpg",
        "/api/package-images/../app.db",
        "/api/package-images/abc.jpg",
        "/api/tasks/1/reports/1/attachments/1",
        "javascript:alert(1)",
    ):
        response = client.post(
            "/api/packages",
            json=package_body(title=f"Bad {len(bad)}", coverImageUrl=bad),
            headers=organizer_headers,
        )
        assert set(response.json().get("fieldErrors", {})) == {"coverImageUrl"}, bad


def test_the_photo_route_never_reaches_other_folders(
    client: TestClient, organizer_headers: dict[str, str], folders: dict[str, Path]
) -> None:
    # A private report attachment has the same kind of random name, but lives in UPLOAD_DIR.
    folders["uploads"].mkdir(parents=True)
    secret = "0123456789abcdef0123456789abcdef.jpg"
    (folders["uploads"] / secret).write_bytes(JPEG)

    assert client.get(f"/api/package-images/{secret}", headers=organizer_headers).status_code == 404
    assert (
        client.get("/api/package-images/..%2F..%2Fapp.db", headers=organizer_headers).status_code
        == 404
    )
