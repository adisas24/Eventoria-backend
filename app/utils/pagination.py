from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import ceil
from typing import Annotated, Any, cast

from fastapi import Query
from pydantic import BaseModel, ConfigDict, NonNegativeInt
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.sql import Select

MAX_PAGE_SIZE = 500
# An upper bound on page too: (page - 1) * size must fit the database integer, or a huge page is a 500 (P14).
MAX_PAGE = 1_000_000


class Page[T](BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    total: NonNegativeInt
    items: Sequence[T]
    pages: NonNegativeInt


class InvalidPaginationError(ValueError):
    def __init__(self, page: int, size: int) -> None:
        super().__init__(
            f"page must be 1-{MAX_PAGE} and size 1-{MAX_PAGE_SIZE}, got page={page} size={size}"
        )


@dataclass(frozen=True)
class PaginationParams:
    """Always bounded: an endpoint (through the Query limits) or internal code alike gets at most a page."""

    page: int
    size: int

    def __post_init__(self) -> None:
        if not 1 <= self.page <= MAX_PAGE or not 1 <= self.size <= MAX_PAGE_SIZE:
            raise InvalidPaginationError(self.page, self.size)


def get_pagination_params(
    page: Annotated[int, Query(ge=1, le=MAX_PAGE, description="Page number")] = 1,
    size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE, description="Page size")] = 50,
) -> PaginationParams:
    return PaginationParams(page=page, size=size)


def paginate[T](query: Select[T], pagination_params: PaginationParams, db: Session) -> Page[T]:
    total = cast(
        int,
        db.scalar(select(func.count()).select_from(query.order_by(None).subquery())),
    )

    limit = pagination_params.size
    offset = (pagination_params.page - 1) * limit
    pages = ceil(total / limit)

    items: list[Any] = list(db.scalars(query.limit(limit).offset(offset)).all())

    return Page(total=total, items=items, pages=pages)
