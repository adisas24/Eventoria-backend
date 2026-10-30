from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field, StringConstraints, ValidationInfo, field_validator

from app.packages.models.event_package import EventType, ExtraUnit, PackageStatus
from app.utils.schemas import MONEY_MAX, CamelCaseModel, CamelCaseResponseModel, Money, UtcDatetime

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=80)]
Summary = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=200)]
Description = Annotated[str, StringConstraints(max_length=5000)]
ItemName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
ItemDescription = Annotated[str, StringConstraints(max_length=300)]
# The browser shows these images; only https, so a page never loads mixed or script content.
# A subset of the RFC 3986 characters, without ' ( ): the value can never break out of an HTML attribute
# or a CSS url().
# Or exactly a photo this server stored itself (POST /api/packages/images): a same-origin path with a
# random hex name, nothing else.
HttpsUrl = Annotated[
    str,
    StringConstraints(
        max_length=500,
        pattern=(
            r"^(https://[A-Za-z0-9._~:/?#\[\]@!$&*+,;=%-]+"
            r"|/api/package-images/[0-9a-f]{32}\.(jpg|png|webp))$"
        ),
    ),
]
Guests = Annotated[int, Field(ge=1, le=2000)]


class IncludedTotalTooHighError(ValueError):
    def __init__(self) -> None:
        super().__init__(f"The included prices must add up to at most {MONEY_MAX}")


class GuestRangeError(ValueError):
    def __init__(self) -> None:
        super().__init__("Must be at least minGuests")


class NullNotAllowedError(ValueError):
    def __init__(self) -> None:
        super().__init__("Must not be null")


class IncludedServiceSchema(CamelCaseModel):
    name: ItemName
    description: ItemDescription = ""
    price: Money


class PackageExtraSchema(CamelCaseModel):
    name: ItemName
    description: ItemDescription = ""
    price: Money
    unit: ExtraUnit


def _check_included_total(services: list[IncludedServiceSchema] | None) -> None:
    # priceFrom is the sum and must fit Money too; a body-only rule, so it runs before any role check.
    if services is not None and sum((service.price for service in services), start=0) > MONEY_MAX:
        raise IncludedTotalTooHighError


def _check_guest_range(max_guests: int | None, info: ValidationInfo) -> None:
    # Only when the body has both (and min_guests passed its own checks); a PATCH with one limit is
    # checked by the service against the stored value. A field validator, so the key is maxGuests.
    min_guests = info.data.get("min_guests")
    if max_guests is not None and min_guests is not None and max_guests < min_guests:
        raise GuestRangeError


class EventPackageCreateRequestSchema(CamelCaseModel):
    """`id`, `priceFrom` and `createdById` are not fields: the server sets them, a body value is ignored."""

    title: Title
    summary: Summary
    description: Description = ""
    event_type: EventType
    min_guests: Guests
    max_guests: Guests
    included_services: Annotated[list[IncludedServiceSchema], Field(min_length=1, max_length=20)]
    extras: Annotated[list[PackageExtraSchema], Field(max_length=20)] = Field(default_factory=list)
    cover_image_url: HttpsUrl | None = None
    gallery_image_urls: Annotated[list[HttpsUrl], Field(max_length=12)] = Field(
        default_factory=list
    )
    status: PackageStatus = PackageStatus.DRAFT

    @field_validator("max_guests")
    @classmethod
    def _max_not_below_min(cls, value: int, info: ValidationInfo) -> int:
        _check_guest_range(value, info)
        return value

    @field_validator("included_services")
    @classmethod
    def _included_total(cls, value: list[IncludedServiceSchema]) -> list[IncludedServiceSchema]:
        _check_included_total(value)
        return value


# PATCH: every field optional; a field that is sent replaces the stored value (lists replace whole lists).
_NOT_NULLABLE = (
    "title",
    "summary",
    "description",
    "event_type",
    "min_guests",
    "max_guests",
    "included_services",
    "extras",
    "gallery_image_urls",
    "status",
)


class EventPackageUpdateRequestSchema(CamelCaseModel):
    title: Title | None = None
    summary: Summary | None = None
    description: Description | None = None
    event_type: EventType | None = None
    min_guests: Guests | None = None
    max_guests: Guests | None = None
    included_services: (
        Annotated[list[IncludedServiceSchema], Field(min_length=1, max_length=20)] | None
    ) = None
    extras: Annotated[list[PackageExtraSchema], Field(max_length=20)] | None = None
    cover_image_url: HttpsUrl | None = None
    gallery_image_urls: Annotated[list[HttpsUrl], Field(max_length=12)] | None = None
    status: PackageStatus | None = None

    @field_validator(*_NOT_NULLABLE, mode="before")
    @classmethod
    def _no_explicit_null(cls, value: Any) -> Any:
        # Runs only for fields that were sent: an explicit null on a required field is 422 (P6 rule).
        if value is None:
            raise NullNotAllowedError
        return value

    @field_validator("max_guests")
    @classmethod
    def _max_not_below_min(cls, value: int | None, info: ValidationInfo) -> int | None:
        _check_guest_range(value, info)
        return value

    @field_validator("included_services")
    @classmethod
    def _included_total(
        cls, value: list[IncludedServiceSchema] | None
    ) -> list[IncludedServiceSchema] | None:
        _check_included_total(value)
        return value


class IncludedServiceResponseSchema(CamelCaseResponseModel):
    name: str
    description: str
    price: Money


class PackageExtraResponseSchema(CamelCaseResponseModel):
    name: str
    description: str
    price: Money
    unit: ExtraUnit


class EventPackageResponseSchema(CamelCaseResponseModel):
    """What guests, clients and staff see: no `createdById` (spec F)."""

    id: int
    title: str
    summary: str
    description: str
    event_type: EventType
    price_from: Money
    min_guests: int
    max_guests: int
    included_services: list[IncludedServiceResponseSchema]
    extras: list[PackageExtraResponseSchema]
    cover_image_url: str | None
    gallery_image_urls: list[str]
    status: PackageStatus
    created_at: UtcDatetime
    updated_at: UtcDatetime


class EventPackageOrganizerResponseSchema(EventPackageResponseSchema):
    """The organizer view adds who created the package."""

    created_by_id: int


class PackageImageUploadResponseSchema(CamelCaseResponseModel):
    url: str
