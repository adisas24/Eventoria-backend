from __future__ import annotations

from app.utils.exceptions import ConflictException, NotFoundException, UnprocessableException


class RequestNotFoundException(NotFoundException):
    """Also for another client's request: a private record is 404, not 403, so ids cannot be probed."""

    def __init__(self) -> None:
        super().__init__(message="Request not found", code="request_not_found")


class PackageNotAvailableException(ConflictException):
    """The chosen package was archived: it exists, but new requests cannot select it."""

    def __init__(self) -> None:
        message = "This package is no longer available"
        super().__init__(
            message=message, code="package_not_available", field_errors={"packageId": message}
        )


class InvalidStatusTransitionException(ConflictException):
    def __init__(self, current: str, wanted: str) -> None:
        super().__init__(
            message=f"A {current} request cannot become {wanted}",
            code="invalid_status_transition",
        )


class RequestRuleException(UnprocessableException):
    """A rule that needs stored data (the package) or today's date, keyed by the field at fault."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(
            message="Validation failed", code="validation_error", field_errors={field: message}
        )
