from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from fastapi import Depends, Path, Query, status

from app.auth.schemas.auth import CurrentUser
from app.database.session_handler import DBAPIRouter
from app.deps import get_current_user, get_di_entity, get_optional_user
from app.packages.exceptions.event_package import PackagePriceRangeException
from app.packages.models.event_package import EventType, PackageStatus
from app.packages.repositories.event_package import PackageFilters
from app.packages.schemas.event_package import (
    EventPackageCreateRequestSchema,
    EventPackageOrganizerResponseSchema,
    EventPackageResponseSchema,
    EventPackageUpdateRequestSchema,
)
from app.packages.services.event_package import IEventPackageService
from app.utils.pagination import Page, PaginationParams, get_pagination_params
from app.utils.schemas import MONEY_MAX

router = DBAPIRouter(prefix="/packages")

# Public routes answer two shapes: the organizer one (with createdById) or the public one. Both are
# declared, organizer first, so FastAPI's response filtering keeps createdById for organizers only.
PackageView = EventPackageOrganizerResponseSchema | EventPackageResponseSchema

# The alias is both the URL template name and the fieldErrors key (P11); the range keeps a huge id from
# overflowing the database integer into a 500 (P15).
PackageId = Annotated[int, Path(ge=1, le=2_147_483_647, alias="packageId")]
QueryMoney = Annotated[Decimal | None, Query(ge=0, le=MONEY_MAX, max_digits=10, decimal_places=2)]


def get_package_filters(
    search: Annotated[str, Query(max_length=80)] = "",
    event_type: Annotated[EventType | None, Query(alias="eventType")] = None,
    min_price: Annotated[QueryMoney, Query(alias="minPrice")] = None,
    max_price: Annotated[QueryMoney, Query(alias="maxPrice")] = None,
    guests: Annotated[int | None, Query(ge=1, le=2000)] = None,
) -> PackageFilters:
    # Needs no stored data, so every caller gets the same answer (it reveals nothing).
    if min_price is not None and max_price is not None and min_price > max_price:
        raise PackagePriceRangeException
    return PackageFilters(
        search=search,
        event_type=event_type,
        min_price=min_price,
        max_price=max_price,
        guests=guests,
    )


@router.get(
    path="",
    summary="List packages",
    description="Published packages for everyone; organizers see every status and may filter by it.",
)
def get_packages(
    # Declared first: a bad token is answered 401 before the filter checks run.
    current_user: Annotated[CurrentUser | None, Depends(get_optional_user)],
    package_service: Annotated[IEventPackageService, Depends(get_di_entity(IEventPackageService))],
    filters: Annotated[PackageFilters, Depends(get_package_filters)],
    pagination_params: Annotated[PaginationParams, Depends(get_pagination_params)],
    status_filter: Annotated[PackageStatus | None, Query(alias="status")] = None,
) -> Page[PackageView]:
    return package_service.list(
        filters=filters,
        status=status_filter,
        pagination_params=pagination_params,
        current_user=current_user,
    )


@router.get(path="/{packageId}", summary="Get package")
def get_package(
    package_id: PackageId,
    current_user: Annotated[CurrentUser | None, Depends(get_optional_user)],
    package_service: Annotated[IEventPackageService, Depends(get_di_entity(IEventPackageService))],
) -> PackageView:
    return package_service.get(package_id=package_id, current_user=current_user)


@router.post(
    path="",
    status_code=status.HTTP_201_CREATED,
    summary="Create package (organizer only)",
)
def create_package(
    data: EventPackageCreateRequestSchema,
    package_service: Annotated[IEventPackageService, Depends(get_di_entity(IEventPackageService))],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> EventPackageOrganizerResponseSchema:
    return package_service.create(data=data, current_user=current_user)


@router.patch(path="/{packageId}", summary="Update package (organizer only)")
def update_package(
    package_id: PackageId,
    data: EventPackageUpdateRequestSchema,
    package_service: Annotated[IEventPackageService, Depends(get_di_entity(IEventPackageService))],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> EventPackageOrganizerResponseSchema:
    return package_service.update(package_id=package_id, data=data, current_user=current_user)


@router.post(path="/{packageId}/archive", summary="Archive package (organizer only)")
def archive_package(
    package_id: PackageId,
    package_service: Annotated[IEventPackageService, Depends(get_di_entity(IEventPackageService))],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
) -> EventPackageOrganizerResponseSchema:
    return package_service.archive(package_id=package_id, current_user=current_user)
