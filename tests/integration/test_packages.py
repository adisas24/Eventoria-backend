"""EventPackage through the whole stack: API, service, repository and a real SQLite database."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from app.database.session_factory import ISessionFactory
from app.packages.models.event_package import EventPackage
from app.users.models.user import User
from app.utils.di import get_from_di_container

pytestmark = pytest.mark.integration

PHOTO = "https://images.unsplash.com/photo-1?auto=format&fit=crop&q=80&w=1200"


def package_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "title": "Garden Wedding",
        "summary": "An open-air ceremony among olive trees.",
        "eventType": "WEDDING",
        "minGuests": 60,
        "maxGuests": 150,
        "includedServices": [
            {"name": "Venue booking", "description": "Garden site.", "price": 1500},
            {"name": "Floral design", "price": 2000.5},
        ],
        "extras": [{"name": "Photography", "price": 1800, "unit": "PER_EVENT"}],
        "coverImageUrl": PHOTO,
        "galleryImageUrls": [PHOTO, PHOTO],
        "status": "PUBLISHED",
    }
    body.update(overrides)
    return body


def create(client: TestClient, headers: dict[str, str], **overrides: Any) -> dict[str, Any]:
    response = client.post("/api/packages", json=package_body(**overrides), headers=headers)
    assert response.status_code == 201, response.text
    data: dict[str, Any] = response.json()
    return data


def db_session() -> Any:
    return get_from_di_container(ISessionFactory)()


# --- create and read -------------------------------------------------------------------------


def test_organizer_creates_a_package_with_derived_price_and_kept_order(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    body = create(client, organizer_headers)

    assert body["priceFrom"] == 3500.5  # Σ included, exact, a JSON number
    assert isinstance(body["priceFrom"], float | int)
    assert [s["name"] for s in body["includedServices"]] == ["Venue booking", "Floral design"]
    assert body["includedServices"][1]["description"] == ""  # optional, default ""
    assert body["galleryImageUrls"] == [PHOTO, PHOTO]
    assert body["createdById"] > 0
    assert body["createdAt"].endswith("Z")


def test_server_set_fields_in_the_body_are_ignored(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    me = client.get("/api/auth/me", headers=organizer_headers).json()

    body = create(client, organizer_headers, id=5, priceFrom=1, createdById=999)

    assert body["id"] != 5
    assert body["priceFrom"] == 3500.5
    assert body["createdById"] == me["id"]


def test_public_sees_published_only_and_no_created_by(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    published = create(client, organizer_headers)
    draft = create(client, organizer_headers, title="Draft Party", status="DRAFT")
    archived = create(client, organizer_headers, title="Old Retreat", status="ARCHIVED")

    listing = client.get("/api/packages").json()
    assert [p["id"] for p in listing["items"]] == [published["id"]]
    assert listing["total"] == 1
    assert "createdById" not in listing["items"][0]

    detail = client.get(f"/api/packages/{published['id']}")
    assert detail.status_code == 200
    assert "createdById" not in detail.json()

    # Hidden and unknown ids give the same 404 body, so ids cannot be probed.
    bodies = {
        client.get(f"/api/packages/{package_id}").text
        for package_id in (draft["id"], archived["id"], 999_999)
    }
    assert bodies == {'{"detail":"Package not found","code":"package_not_found"}'}


@pytest.mark.parametrize("viewer", ["client", "staff"])
def test_clients_and_staff_see_published_only(
    client: TestClient,
    organizer_headers: dict[str, str],
    auth_headers: dict[str, str],
    staff_headers: dict[str, str],
    viewer: str,
) -> None:
    headers = auth_headers if viewer == "client" else staff_headers
    create(client, organizer_headers)
    draft = create(client, organizer_headers, title="Draft Party", status="DRAFT")

    # Even an explicit status filter is ignored for non-organizers.
    items = client.get("/api/packages?status=DRAFT", headers=headers).json()["items"]
    assert [p["status"] for p in items] == ["PUBLISHED"]
    assert all("createdById" not in p for p in items)
    assert client.get(f"/api/packages/{draft['id']}", headers=headers).status_code == 404


def test_organizer_sees_every_status_and_can_filter_by_it(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    create(client, organizer_headers)
    draft = create(client, organizer_headers, title="Draft Party", status="DRAFT")

    everything = client.get("/api/packages", headers=organizer_headers).json()
    assert everything["total"] == 2
    drafts = client.get("/api/packages?status=DRAFT", headers=organizer_headers).json()
    assert [p["id"] for p in drafts["items"]] == [draft["id"]]
    assert "createdById" in drafts["items"][0]
    detail = client.get(f"/api/packages/{draft['id']}", headers=organizer_headers).json()
    assert "createdById" in detail


def test_list_filters_and_newest_first(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    small = create(
        client,
        organizer_headers,
        title="Small Dinner",
        eventType="BIRTHDAY",
        minGuests=10,
        maxGuests=30,
        includedServices=[{"name": "Dinner", "price": 900}],
    )
    big = create(client, organizer_headers)  # created later

    assert [p["id"] for p in client.get("/api/packages").json()["items"]] == [
        big["id"],
        small["id"],
    ]
    assert [p["id"] for p in client.get("/api/packages?eventType=BIRTHDAY").json()["items"]] == [
        small["id"]
    ]
    assert [p["id"] for p in client.get("/api/packages?guests=100").json()["items"]] == [big["id"]]
    assert [p["id"] for p in client.get("/api/packages?maxPrice=1000").json()["items"]] == [
        small["id"]
    ]
    assert [p["id"] for p in client.get("/api/packages?minPrice=1000").json()["items"]] == [
        big["id"]
    ]
    assert client.get("/api/packages?search=dinner").json()["total"] == 1


@pytest.mark.parametrize("pattern", ["%", "_"])
def test_search_wildcards_match_literally(
    client: TestClient, organizer_headers: dict[str, str], pattern: str
) -> None:
    create(client, organizer_headers)

    assert client.get(f"/api/packages?search={pattern}").json()["total"] == 0


# --- writes: permissions -----------------------------------------------------------------------


def test_writes_without_a_token_are_401(client: TestClient) -> None:
    assert client.post("/api/packages", json=package_body()).status_code == 401
    assert client.patch("/api/packages/1", json={"title": "New"}).status_code == 401
    assert client.post("/api/packages/1/archive").status_code == 401


@pytest.mark.parametrize("who", ["client", "staff"])
def test_non_organizers_get_403_for_every_id(
    client: TestClient,
    organizer_headers: dict[str, str],
    auth_headers: dict[str, str],
    staff_headers: dict[str, str],
    who: str,
) -> None:
    headers = auth_headers if who == "client" else staff_headers
    draft = create(client, organizer_headers, status="DRAFT")
    forbidden = {"detail": "Only organizers can do this", "code": "organizer_only"}

    created = client.post("/api/packages", json=package_body(title="Mine"), headers=headers)
    assert (created.status_code, created.json()) == (403, forbidden)
    # A valid body: the role is checked before the lookup, so a DRAFT id and an unknown id answer alike.
    for package_id in (draft["id"], 999_999):
        patched = client.patch(
            f"/api/packages/{package_id}", json={"title": "X y z"}, headers=headers
        )
        archived = client.post(f"/api/packages/{package_id}/archive", headers=headers)
        assert (patched.status_code, patched.json()) == (403, forbidden)
        assert (archived.status_code, archived.json()) == (403, forbidden)


# --- writes: update, archive, conflicts ---------------------------------------------------------


def test_patch_replaces_sent_lists_keeps_omitted_ones_and_recomputes_price(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    package = create(client, organizer_headers)

    response = client.patch(
        f"/api/packages/{package['id']}",
        json={  # same length as before: the old rows must go first (UNIQUE package_id, position)
            "includedServices": [
                {"name": "Catering", "price": 100.25},
                {"name": "Music", "price": 200},
            ]
        },
        headers=organizer_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert [s["name"] for s in body["includedServices"]] == ["Catering", "Music"]
    assert body["priceFrom"] == 300.25
    assert [e["name"] for e in body["extras"]] == ["Photography"]  # omitted: kept
    assert body["galleryImageUrls"] == [PHOTO, PHOTO]


def test_updated_at_advances_after_a_lists_only_patch_and_after_archive(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    package = create(client, organizer_headers)
    past = datetime(2020, 1, 1, tzinfo=UTC)

    for action in ("patch", "archive"):
        # SQLite's CURRENT_TIMESTAMP has one-second resolution: start from a fixed past instant.
        with db_session() as session:
            session.execute(
                update(EventPackage).where(EventPackage.id == package["id"]).values(updated_at=past)
            )
            session.commit()

        if action == "patch":
            response = client.patch(
                f"/api/packages/{package['id']}",
                json={"extras": []},
                headers=organizer_headers,
            )
        else:
            response = client.post(
                f"/api/packages/{package['id']}/archive", headers=organizer_headers
            )

        assert response.status_code == 200, response.text
        assert response.json()["updatedAt"] > "2020-01-01T00:00:00Z"
        with db_session() as session:
            stored = session.scalar(
                select(EventPackage.updated_at).where(EventPackage.id == package["id"])
            )
        assert stored is not None
        assert stored.replace(tzinfo=UTC) > past


def test_archive_is_idempotent(client: TestClient, organizer_headers: dict[str, str]) -> None:
    package = create(client, organizer_headers)

    for _ in range(2):
        response = client.post(f"/api/packages/{package['id']}/archive", headers=organizer_headers)
        assert (response.status_code, response.json()["status"]) == (200, "ARCHIVED")


def test_organizer_can_publish_a_draft_and_restore_an_archived_package(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    draft = create(client, organizer_headers, status="DRAFT")

    published = client.patch(
        f"/api/packages/{draft['id']}", json={"status": "PUBLISHED"}, headers=organizer_headers
    )
    assert published.json()["status"] == "PUBLISHED"
    assert client.get(f"/api/packages/{draft['id']}").status_code == 200

    client.post(f"/api/packages/{draft['id']}/archive", headers=organizer_headers)
    restored = client.patch(
        f"/api/packages/{draft['id']}", json={"status": "DRAFT"}, headers=organizer_headers
    )
    assert restored.json()["status"] == "DRAFT"


@pytest.mark.parametrize("taken", ["Garden Wedding", "  garden WEDDING  "])
def test_duplicate_title_is_409_case_insensitive(
    client: TestClient, organizer_headers: dict[str, str], taken: str
) -> None:
    create(client, organizer_headers)
    other = create(client, organizer_headers, title="Another Package")
    conflict = {
        "detail": "Package title is already used",
        "code": "package_title_taken",
        "fieldErrors": {"title": "Package title is already used"},
    }

    created = client.post(
        "/api/packages", json=package_body(title=taken), headers=organizer_headers
    )
    renamed = client.patch(
        f"/api/packages/{other['id']}", json={"title": taken}, headers=organizer_headers
    )

    assert (created.status_code, created.json()) == (409, conflict)
    assert (renamed.status_code, renamed.json()) == (409, conflict)


def test_patch_and_archive_unknown_id_is_404_for_organizers(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    assert (
        client.patch(
            "/api/packages/999", json={"title": "X y z"}, headers=organizer_headers
        ).status_code
        == 404
    )
    assert client.post("/api/packages/999/archive", headers=organizer_headers).status_code == 404


# --- validation ----------------------------------------------------------------------------------


def test_partial_patch_is_checked_against_the_stored_guest_limits(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    package = create(client, organizer_headers)  # 60-150

    response = client.patch(
        f"/api/packages/{package['id']}", json={"maxGuests": 10}, headers=organizer_headers
    )

    assert response.status_code == 422
    assert response.json() == {
        "detail": "Validation failed",
        "code": "validation_error",
        "fieldErrors": {"maxGuests": "Must be at least minGuests"},
    }


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"maxGuests": 10}, "maxGuests"),  # below minGuests 60, in the create body
        ({"title": "  ab  "}, "title"),  # 2 characters after trimming
        ({"coverImageUrl": "http://example.com/a.jpg"}, "coverImageUrl"),
        ({"includedServices": []}, "includedServices"),
        (
            {
                "includedServices": [
                    {"name": "A b", "price": 99999999.99},
                    {"name": "C d", "price": 1},
                ]
            },
            "includedServices",
        ),
        ({"includedServices": [{"name": "A b", "price": 1.234}]}, "includedServices.0.price"),
        ({"extras": [{"name": "A b", "price": 1, "unit": "PER_HOUR"}]}, "extras.0.unit"),
        ({"galleryImageUrls": ["ftp://x"]}, "galleryImageUrls.0"),
    ],
)
def test_invalid_create_body_is_422_with_the_field_key(
    client: TestClient, organizer_headers: dict[str, str], overrides: dict[str, Any], field: str
) -> None:
    response = client.post(
        "/api/packages", json=package_body(**overrides), headers=organizer_headers
    )

    assert response.status_code == 422, response.text
    assert set(response.json()["fieldErrors"]) == {field}


@pytest.mark.parametrize(
    "field",
    [
        "title",
        "summary",
        "description",
        "eventType",
        "minGuests",
        "maxGuests",
        "includedServices",
        "extras",
        "galleryImageUrls",
        "status",
    ],
)
def test_patch_with_explicit_null_for_a_required_field_is_422(
    client: TestClient, organizer_headers: dict[str, str], field: str
) -> None:
    package = create(client, organizer_headers)

    response = client.patch(
        f"/api/packages/{package['id']}", json={field: None}, headers=organizer_headers
    )

    assert response.status_code == 422
    assert set(response.json()["fieldErrors"]) == {field}


def test_patch_can_clear_the_cover_image(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    package = create(client, organizer_headers)

    response = client.patch(
        f"/api/packages/{package['id']}", json={"coverImageUrl": None}, headers=organizer_headers
    )

    assert (response.status_code, response.json()["coverImageUrl"]) == (200, None)


@pytest.mark.parametrize(
    ("query", "field"),
    [
        ("minPrice=500&maxPrice=100", "maxPrice"),
        ("guests=0", "guests"),
        ("guests=2001", "guests"),
        ("eventType=PARTY", "eventType"),
        ("status=GONE", "status"),
        ("search=" + "a" * 81, "search"),
        ("page=1000001", "page"),
        ("size=0", "size"),
        ("minPrice=-1", "minPrice"),
        ("maxPrice=1.234", "maxPrice"),
        ("maxPrice=100000000", "maxPrice"),
    ],
)
def test_invalid_list_query_is_422_with_the_field_key(
    client: TestClient, query: str, field: str
) -> None:
    response = client.get(f"/api/packages?{query}")

    assert response.status_code == 422, response.text
    assert set(response.json()["fieldErrors"]) == {field}


@pytest.mark.parametrize("package_id", ["abc", "0", "2147483648"])
def test_invalid_package_id_is_422_package_id(
    client: TestClient, organizer_headers: dict[str, str], package_id: str
) -> None:
    responses = [
        client.get(f"/api/packages/{package_id}"),
        client.patch(
            f"/api/packages/{package_id}", json={"title": "X y z"}, headers=organizer_headers
        ),
        client.post(f"/api/packages/{package_id}/archive", headers=organizer_headers),
    ]

    for response in responses:
        assert response.status_code == 422, response.text
        assert set(response.json()["fieldErrors"]) == {"packageId"}


def test_invalid_json_is_422_with_the_body_key(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    response = client.post(
        "/api/packages",
        content="{not json",
        headers={**organizer_headers, "content-type": "application/json"},
    )

    assert response.status_code == 422
    assert set(response.json()["fieldErrors"]) == {"body"}


def test_bad_token_on_a_public_route_is_401_not_a_guest(client: TestClient) -> None:
    # Framework canary: with a Pydantic-invalid query, FastAPI 0.115 still answers the token first.
    response = client.get("/api/packages?guests=0", headers={"Authorization": "Token x"})

    assert (response.status_code, response.json()["code"]) == (401, "invalid_token")


# --- database constraints -------------------------------------------------------------------------


def test_deleting_the_organizer_of_a_package_is_restricted(
    client: TestClient, organizer_headers: dict[str, str]
) -> None:
    package = create(client, organizer_headers)

    # SQLite enforces the foreign key at the statement (the FK pragma is on in SessionFactory).
    with db_session() as session, pytest.raises(IntegrityError):
        session.execute(delete(User).where(User.id == package["createdById"]))


@pytest.mark.parametrize(
    "url",
    [
        PHOTO,
        "https://cdn.example.com/a%20b/photo.jpg",
        "https://example.com/path?x=1&y=[2]#frag",
        "https://example.com/" + "a" * 480,  # exactly 500 characters
    ],
)
def test_https_urls_with_url_safe_characters_are_accepted(
    client: TestClient, organizer_headers: dict[str, str], url: str
) -> None:
    body = create(client, organizer_headers, coverImageUrl=url, galleryImageUrls=[url])

    assert body["coverImageUrl"] == url
    assert body["galleryImageUrls"] == [url]


@pytest.mark.parametrize(
    "url",
    [
        "HTTPS://example.com/a.jpg",  # the scheme must be lowercase https://
        "http://example.com/a.jpg",
        "https://example.com/a b.jpg",  # spaces must be percent-encoded
        "https://example.com/a.jpg ",  # not trimmed
        'https://example.com/x"<>',
        "https://example.com/'x'",
        "https://example.com/(x)",
        "https://example.com/č.jpg",  # non-ASCII must be percent-encoded
        "https://example.com/" + "a" * 481,  # 501 characters
    ],
)
def test_other_urls_are_422_on_the_url_field(
    client: TestClient, organizer_headers: dict[str, str], url: str
) -> None:
    cover = client.post(
        "/api/packages", json=package_body(coverImageUrl=url), headers=organizer_headers
    )
    gallery = client.post(
        "/api/packages", json=package_body(galleryImageUrls=[PHOTO, url]), headers=organizer_headers
    )

    assert cover.status_code == 422
    assert set(cover.json()["fieldErrors"]) == {"coverImageUrl"}
    assert gallery.status_code == 422
    assert set(gallery.json()["fieldErrors"]) == {"galleryImageUrls.1"}
