from __future__ import annotations

from app.utils.exceptions import ConflictException, NotFoundException, UnprocessableException


class PackageNotFoundException(NotFoundException):
    """Also for a package the caller may not see: hidden and unknown ids answer the same."""

    def __init__(self) -> None:
        super().__init__(message="Package not found", code="package_not_found")


class PackageTitleTakenException(ConflictException):
    def __init__(self) -> None:
        message = "Package title is already used"
        super().__init__(
            message=message, code="package_title_taken", field_errors={"title": message}
        )


class PackageGuestRangeException(UnprocessableException):
    """A PATCH that, merged with the stored values, would leave maxGuests below minGuests."""

    def __init__(self) -> None:
        message = "Must be at least minGuests"
        super().__init__(
            message="Validation failed",
            code="validation_error",
            field_errors={"maxGuests": message},
        )


class PackagePriceRangeException(UnprocessableException):
    """List query with minPrice above maxPrice; a query rule, so it is keyed by the parameter alias."""

    def __init__(self) -> None:
        super().__init__(
            message="Validation failed",
            code="validation_error",
            field_errors={"maxPrice": "Must be at least minPrice"},
        )
