from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import selectinload
from sqlalchemy.sql import Select

from app.database.session_factory import ISessionFactory
from app.packages.models.event_package import (
    EventPackage,
    EventType,
    PackageExtra,
    PackageGalleryImage,
    PackageIncludedService,
    PackageStatus,
)
from app.utils.di import inject
from app.utils.pagination import Page, PaginationParams, paginate


@dataclass(frozen=True)
class PackageFilters:
    search: str = ""
    event_type: EventType | None = None
    min_price: Decimal | None = None
    max_price: Decimal | None = None
    guests: int | None = None


class IEventPackageRepository(Protocol):
    def get_all(
        self,
        filters: PackageFilters,
        statuses: Sequence[PackageStatus],
        pagination_params: PaginationParams,
    ) -> Page[EventPackage]: ...

    def get_by_id(
        self, package_id: int, statuses: Sequence[PackageStatus]
    ) -> EventPackage | None: ...

    def add(self, package: EventPackage) -> EventPackage: ...

    def replace_included_services(
        self, package: EventPackage, items: list[PackageIncludedService]
    ) -> None: ...

    def replace_extras(self, package: EventPackage, items: list[PackageExtra]) -> None: ...

    def replace_gallery_images(
        self, package: EventPackage, items: list[PackageGalleryImage]
    ) -> None: ...

    def is_published_image(self, url: str) -> bool: ...

    def flush(self) -> None: ...


def _with_children(query: Select[EventPackage]) -> Select[EventPackage]:
    # Children for every row in a fixed number of queries, not one per package (/check-n1).
    return query.options(
        selectinload(EventPackage.included_services),
        selectinload(EventPackage.extras),
        selectinload(EventPackage.gallery_images),
    )


@inject(alias=IEventPackageRepository)
class EventPackageRepository(IEventPackageRepository):
    def __init__(self, session_factory: ISessionFactory) -> None:
        self._session_factory = session_factory

    def get_all(
        self,
        filters: PackageFilters,
        statuses: Sequence[PackageStatus],
        pagination_params: PaginationParams,
    ) -> Page[EventPackage]:
        db = self._session_factory()
        # Visibility is part of the query, so the total never counts packages the caller may not see.
        query = select(EventPackage).where(EventPackage.status.in_(statuses))
        if filters.search:
            # autoescape: % and _ in the search text match literally (P7 pattern).
            query = query.where(EventPackage.title.icontains(filters.search, autoescape=True))
        if filters.event_type is not None:
            query = query.where(EventPackage.event_type == filters.event_type)
        if filters.min_price is not None:
            query = query.where(EventPackage.price_from >= filters.min_price)
        if filters.max_price is not None:
            query = query.where(EventPackage.price_from <= filters.max_price)
        if filters.guests is not None:
            query = query.where(
                EventPackage.min_guests <= filters.guests, EventPackage.max_guests >= filters.guests
            )
        query = _with_children(query).order_by(
            EventPackage.created_at.desc(), EventPackage.id.desc()
        )
        return paginate(query=query, pagination_params=pagination_params, db=db)

    def get_by_id(self, package_id: int, statuses: Sequence[PackageStatus]) -> EventPackage | None:
        db = self._session_factory()
        # One query: a hidden package and an unknown id both come back as None (the same 404).
        query = _with_children(
            select(EventPackage).where(
                EventPackage.id == package_id, EventPackage.status.in_(statuses)
            )
        )
        return db.scalar(query)

    def add(self, package: EventPackage) -> EventPackage:
        db = self._session_factory()
        db.add(package)
        db.flush()  # assigns ids; the endpoint's session handler commits (ADR-009)
        return package

    # Replacing a list: clear and flush first, so the old rows are deleted before the new ones are
    # inserted; otherwise UNIQUE(package_id, position) collides inside one flush (spec B).
    def replace_included_services(
        self, package: EventPackage, items: list[PackageIncludedService]
    ) -> None:
        db = self._session_factory()
        package.included_services.clear()
        db.flush()
        package.included_services.extend(items)
        db.flush()

    def replace_extras(self, package: EventPackage, items: list[PackageExtra]) -> None:
        db = self._session_factory()
        package.extras.clear()
        db.flush()
        package.extras.extend(items)
        db.flush()

    def replace_gallery_images(
        self, package: EventPackage, items: list[PackageGalleryImage]
    ) -> None:
        db = self._session_factory()
        package.gallery_images.clear()
        db.flush()
        package.gallery_images.extend(items)
        db.flush()

    def flush(self) -> None:
        self._session_factory().flush()

    def is_published_image(self, url: str) -> bool:
        # The cover or a gallery photo of at least one PUBLISHED package.
        db = self._session_factory()
        in_gallery = exists().where(
            PackageGalleryImage.package_id == EventPackage.id, PackageGalleryImage.url == url
        )
        query = select(
            exists().where(
                EventPackage.status == PackageStatus.PUBLISHED,
                or_(EventPackage.cover_image_url == url, in_gallery),
            )
        )
        return bool(db.scalar(query))
