from __future__ import annotations

import pytest
from fastapi import FastAPI

from app.utils.pagination import MAX_PAGE_SIZE, InvalidPaginationError, PaginationParams

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("page", "size"), [(0, 10), (-1, 10), (1_000_001, 10), (1, 0), (1, -1), (1, 501)]
)
def test_pagination_params_outside_bounds_are_refused(page: int, size: int) -> None:
    # Internal callers get the same bounds as the Query parameters: no unbounded page anywhere.
    with pytest.raises(InvalidPaginationError):
        PaginationParams(page=page, size=size)


@pytest.mark.parametrize("size", [1, MAX_PAGE_SIZE])
def test_pagination_params_accept_the_bounds(size: int) -> None:
    assert PaginationParams(page=1, size=size).size == size


def test_pages_is_a_required_integer_in_the_openapi_schema(app: FastAPI) -> None:
    schema = app.openapi()["components"]["schemas"]["Page_ListingResponseSchema_"]

    assert schema["properties"]["pages"]["type"] == "integer"  # not `integer | null`
    assert "pages" in schema["required"]
