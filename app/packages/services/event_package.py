from __future__ import annotations

from decimal import Decimal
from typing import Protocol

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.auth.exceptions.auth import OrganizerOnlyException
from app.auth.schemas.auth import CurrentUser
from app.packages.exceptions.event_package import (
    PackageGuestRangeException,
    PackageNotFoundException,
    PackageTitleTakenException,
)
from app.packages.models.event_package import (
    EventPackage,
    PackageExtra,
    PackageGalleryImage,
    PackageIncludedService,
    PackageStatus,
)
from app.packages.repositories.event_package import IEventPackageRepository, PackageFilters
from app.packages.schemas.event_package import (
    EventPackageCreateRequestSchema,
    EventPackageOrganizerResponseSchema,
    EventPackageResponseSchema,
    EventPackageUpdateRequestSchema,
    IncludedServiceSchema,
    PackageExtraSchema,
)
from app.users.models.user import UserRole
from app.utils.di import inject
from app.utils.pagination import Page, PaginationParams

ALL_STATUSES = tuple(PackageStatus)
PUBLIC_STATUSES = (PackageStatus.PUBLISHED,)


class IEventPackageService(Protocol):
    def list(
        self,
        filters: PackageFilters,
        status: PackageStatus | None,
        pagination_params: PaginationParams,
        current_user: CurrentUser | None,
    ) -> Page[EventPackageResponseSchema]: ...

    def get(
        self, package_id: int, current_user: CurrentUser | None
    ) -> EventPackageResponseSchema: ...

    def create(
        self, data: EventPackageCreateRequestSchema, current_user: CurrentUser
    ) -> EventPackageOrganizerResponseSchema: ...

    def update(
        self, package_id: int, data: EventPackageUpdateRequestSchema, current_user: CurrentUser
    ) -> EventPackageOrganizerResponseSchema: ...

    def archive(
        self, package_id: int, current_user: CurrentUser
    ) -> EventPackageOrganizerResponseSchema: ...


def _is_organizer(current_user: CurrentUser | None) -> bool:
    # Allow-list: name the role that may, never the ones that may not.
    return current_user is not None and current_user.role == UserRole.ORGANIZER


def _ensure_organizer(current_user: CurrentUser) -> None:
    # Before any lookup, so a non-organizer gets 403 for every id and cannot probe hidden ones.
    if not _is_organizer(current_user):
        raise OrganizerOnlyException


def _included(items: list[IncludedServiceSchema]) -> list[PackageIncludedService]:
    return [
        PackageIncludedService(
            position=position, name=item.name, description=item.description, price=item.price
        )
        for position, item in enumerate(items)
    ]


def _extras(items: list[PackageExtraSchema]) -> list[PackageExtra]:
    return [
        PackageExtra(
            position=position,
            name=item.name,
            description=item.description,
            price=item.price,
            unit=item.unit,
        )
        for position, item in enumerate(items)
    ]


def _gallery(urls: list[str]) -> list[PackageGalleryImage]:
    return [PackageGalleryImage(position=position, url=url) for position, url in enumerate(urls)]


def _response_fields(package: EventPackage) -> dict[str, object]:
    return {
        "id": package.id,
        "title": package.title,
        "summary": package.summary,
        "description": package.description,
        "event_type": package.event_type,
        "price_from": package.price_from,
        "min_guests": package.min_guests,
        "max_guests": package.max_guests,
        "included_services": package.included_services,
        "extras": package.extras,
        "cover_image_url": package.cover_image_url,
        "gallery_image_urls": [image.url for image in package.gallery_images],
        "status": package.status,
        "created_at": package.created_at,
        "updated_at": package.updated_at,
    }


def _organizer_response(package: EventPackage) -> EventPackageOrganizerResponseSchema:
    return EventPackageOrganizerResponseSchema.model_validate(
        {**_response_fields(package), "created_by_id": package.created_by_id}
    )


def _response(
    package: EventPackage, current_user: CurrentUser | None
) -> EventPackageResponseSchema:
    if _is_organizer(current_user):
        return _organizer_response(package)
    # Guests, clients and staff: the createdById key is left out entirely (spec F).
    return EventPackageResponseSchema.model_validate(_response_fields(package))


def _is_title_conflict(error: IntegrityError) -> bool:
    # Only the title_key UNIQUE is a 409; anything else is a real bug and stays a 500.
    return "title_key" in str(error.orig)


@inject(alias=IEventPackageService)
class EventPackageService(IEventPackageService):
    def __init__(self, package_repository: IEventPackageRepository) -> None:
        self._package_repository = package_repository

    def list(
        self,
        filters: PackageFilters,
        status: PackageStatus | None,
        pagination_params: PaginationParams,
        current_user: CurrentUser | None,
    ) -> Page[EventPackageResponseSchema]:
        if _is_organizer(current_user):
            statuses = ALL_STATUSES if status is None else (status,)
        else:
            statuses = PUBLIC_STATUSES  # the status filter is honoured for organizers only
        page = self._package_repository.get_all(filters, statuses, pagination_params)
        return Page(
            total=page.total,
            items=[_response(package, current_user) for package in page.items],
            pages=page.pages,
        )

    def get(self, package_id: int, current_user: CurrentUser | None) -> EventPackageResponseSchema:
        statuses = ALL_STATUSES if _is_organizer(current_user) else PUBLIC_STATUSES
        package = self._package_repository.get_by_id(package_id, statuses)
        if package is None:
            raise PackageNotFoundException
        return _response(package, current_user)

    def create(
        self, data: EventPackageCreateRequestSchema, current_user: CurrentUser
    ) -> EventPackageOrganizerResponseSchema:
        _ensure_organizer(current_user)
        package = EventPackage(
            title=data.title,
            summary=data.summary,
            description=data.description,
            event_type=data.event_type,
            min_guests=data.min_guests,
            max_guests=data.max_guests,
            cover_image_url=data.cover_image_url,
            status=data.status,
            # Server-set, never from the body (ADR-006, spec D).
            created_by_id=current_user.id,
            price_from=sum((item.price for item in data.included_services), start=Decimal(0)),
            included_services=_included(data.included_services),
            extras=_extras(data.extras),
            gallery_images=_gallery(data.gallery_image_urls),
        )
        try:
            package = self._package_repository.add(package)
        except IntegrityError as e:
            if _is_title_conflict(e):
                raise PackageTitleTakenException from e
            raise
        return _organizer_response(package)

    def update(
        self, package_id: int, data: EventPackageUpdateRequestSchema, current_user: CurrentUser
    ) -> EventPackageOrganizerResponseSchema:
        _ensure_organizer(current_user)
        package = self._get_any_or_raise(package_id)
        changes = data.model_dump(exclude_unset=True)

        # A PATCH with only one guest limit is checked against the stored other one.
        min_guests = changes.get("min_guests", package.min_guests)
        max_guests = changes.get("max_guests", package.max_guests)
        if max_guests < min_guests:
            raise PackageGuestRangeException

        for field in ("title", "summary", "description", "event_type", "cover_image_url", "status"):
            if field in changes:
                setattr(package, field, changes[field])
        package.min_guests = min_guests
        package.max_guests = max_guests
        # Write the plain fields first, so a title clash is mapped to 409 here and not raised from
        # inside a list replacement below.
        self._flush_or_title_conflict()

        if data.included_services is not None:
            self._package_repository.replace_included_services(
                package, _included(data.included_services)
            )
            package.price_from = sum(
                (item.price for item in data.included_services), start=Decimal(0)
            )
        if data.extras is not None:
            self._package_repository.replace_extras(package, _extras(data.extras))
        if data.gallery_image_urls is not None:
            self._package_repository.replace_gallery_images(
                package, _gallery(data.gallery_image_urls)
            )
        return self._touch_and_respond(package)

    def archive(
        self, package_id: int, current_user: CurrentUser
    ) -> EventPackageOrganizerResponseSchema:
        _ensure_organizer(current_user)
        package = self._get_any_or_raise(package_id)
        package.status = PackageStatus.ARCHIVED  # idempotent: archiving again is a plain 200
        return self._touch_and_respond(package)

    def _get_any_or_raise(self, package_id: int) -> EventPackage:
        package = self._package_repository.get_by_id(package_id, ALL_STATUSES)
        if package is None:
            raise PackageNotFoundException
        return package

    def _touch_and_respond(self, package: EventPackage) -> EventPackageOrganizerResponseSchema:
        # Set explicitly: onupdate would not fire when only child rows changed. SQL-side time.
        package.updated_at = func.now()  # SQL expression, reloaded after flush
        self._flush_or_title_conflict()
        return _organizer_response(package)

    def _flush_or_title_conflict(self) -> None:
        try:
            self._package_repository.flush()
        except IntegrityError as e:
            if _is_title_conflict(e):
                raise PackageTitleTakenException from e
            raise
