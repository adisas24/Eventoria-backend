from __future__ import annotations

from app.utils.exceptions import ConflictException, ForbiddenException, UnauthenticatedException


class InvalidCredentialsException(UnauthenticatedException):
    def __init__(self) -> None:
        # One message for a wrong email and a wrong password: the API must not reveal which emails exist.
        super().__init__(message="Invalid email or password", code="invalid_credentials")


class InvalidTokenException(UnauthenticatedException):
    def __init__(self) -> None:
        super().__init__(message="Invalid or expired token", code="invalid_token")


class NotAuthenticatedException(UnauthenticatedException):
    def __init__(self) -> None:
        super().__init__(message="Authentication required", code="not_authenticated")


class EmailAlreadyRegisteredException(ConflictException):
    def __init__(self) -> None:
        message = "Email is already registered"
        super().__init__(
            message=message, code="email_already_registered", field_errors={"email": message}
        )


class OrganizerOnlyException(ForbiddenException):
    """A route open to one role only: checked in the service, before any record is looked up."""

    def __init__(self) -> None:
        super().__init__(message="Only organizers can do this", code="organizer_only")


class ClientOnlyException(ForbiddenException):
    """A route only clients (and guests) may use, e.g. sending an event request."""

    def __init__(self) -> None:
        super().__init__(message="Only clients can do this", code="client_only")


class StaffOnlyException(ForbiddenException):
    """A route only staff may use, e.g. writing a report on their own task."""

    def __init__(self) -> None:
        super().__init__(message="Only staff members can do this", code="staff_only")


class RoleNotAllowedException(ForbiddenException):
    """A route some roles may call (clients for their own data, organizers for all), but not this one."""

    def __init__(self) -> None:
        super().__init__(message="Your role cannot do this", code="role_not_allowed")
