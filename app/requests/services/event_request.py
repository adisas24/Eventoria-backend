from __future__ import annotations

from typing import Protocol

from sqlalchemy import func

from app.auth.exceptions.auth import (
    ClientOnlyException,
    OrganizerOnlyException,
    RoleNotAllowedException,
)
from app.auth.schemas.auth import CurrentUser
from app.packages.exceptions.event_package import PackageNotFoundException
from app.packages.models.event_package import PackageStatus
from app.packages.repositories.event_package import IEventPackageRepository
from app.requests.exceptions.event_request import (
    InvalidStatusTransitionException,
    PackageNotAvailableException,
    RequestNotFoundException,
    RequestRuleException,
)
from app.requests.models.event_request import (
    ALLOWED_TRANSITIONS,
    NOTE_REQUIRED,
    EventRequest,
    RequestStatus,
)
from app.requests.repositories.event_request import IEventRequestRepository, RequestFilters
from app.requests.schemas.event_request import (
    EventRequestCreateRequestSchema,
    EventRequestOrganizerResponseSchema,
    EventRequestResponseSchema,
    NotificationSchema,
    RequestColorUpdateSchema,
    RequestStatusUpdateSchema,
)
from app.users.models.user import UserRole
from app.utils.clock import IClock
from app.utils.di import inject
from app.utils.pagination import Page, PaginationParams

ALL_PACKAGE_STATUSES = tuple(PackageStatus)


class IEventRequestService(Protocol):
    def create(
        self, data: EventRequestCreateRequestSchema, current_user: CurrentUser | None
    ) -> EventRequestResponseSchema: ...

    def list(
        self,
        filters: RequestFilters,
        pagination_params: PaginationParams,
        current_user: CurrentUser,
    ) -> Page[EventRequestResponseSchema]: ...

    def get(self, request_id: int, current_user: CurrentUser) -> EventRequestResponseSchema: ...

    def update_status(
        self, request_id: int, data: RequestStatusUpdateSchema, current_user: CurrentUser
    ) -> EventRequestOrganizerResponseSchema: ...

    def set_color(
        self, request_id: int, data: RequestColorUpdateSchema, current_user: CurrentUser
    ) -> EventRequestOrganizerResponseSchema: ...

    def mark_seen(
        self, request_id: int, current_user: CurrentUser
    ) -> EventRequestOrganizerResponseSchema: ...


def _is(current_user: CurrentUser | None, role: UserRole) -> bool:
    # Allow-list: name the role that may, never the ones that may not.
    return current_user is not None and current_user.role == role


def _ensure_organizer(current_user: CurrentUser) -> None:
    # Before any lookup, so a non-organizer gets 403 for every id and cannot probe them.
    if not _is(current_user, UserRole.ORGANIZER):
        raise OrganizerOnlyException


def _fields(request: EventRequest, notification: NotificationSchema | None) -> dict[str, object]:
    return {
        "id": request.id,
        "client_id": request.client_id,
        "package_id": request.package_id,
        "event_type": request.event_type,
        "event_date": request.event_date,
        "preferred_meeting_date": request.preferred_meeting_date,
        "preferred_meeting_time": request.preferred_meeting_time,
        "guest_count": request.guest_count,
        "location": request.location,
        "budget": request.budget,
        "contact_name": request.contact_name,
        "contact_email": request.contact_email,
        "contact_phone": request.contact_phone,
        "message": request.message,
        "privacy_consent": request.privacy_consent,
        "status": request.status,
        "organizer_note": request.organizer_note,
        "status_changed_at": request.status_changed_at,
        "created_at": request.created_at,
        "updated_at": request.updated_at,
        "package": request.package,
        "notification": notification,
    }


def _organizer_response(request: EventRequest) -> EventRequestOrganizerResponseSchema:
    return EventRequestOrganizerResponseSchema.model_validate(
        {
            **_fields(request, NotificationSchema()),
            "client": request.client,
            "client_contact_id": None,  # ClientContact is not built in the MVP (ADR-021 link: none)
            "planning_color": request.planning_color,
            "seen_by_organizer_at": request.seen_by_organizer_at,
        }
    )


def _sender_response(
    request: EventRequest, notification: NotificationSchema | None
) -> EventRequestResponseSchema:
    # Guests and clients: no client summary, contact link, colour or read state (ADR-021).
    return EventRequestResponseSchema.model_validate(_fields(request, notification))


@inject(alias=IEventRequestService)
class EventRequestService(IEventRequestService):
    def __init__(
        self,
        request_repository: IEventRequestRepository,
        package_repository: IEventPackageRepository,
        clock: IClock,
    ) -> None:
        self._request_repository = request_repository
        self._package_repository = package_repository
        self._clock = clock

    def create(
        self, data: EventRequestCreateRequestSchema, current_user: CurrentUser | None
    ) -> EventRequestResponseSchema:
        # Guests (no token) and clients send requests; the team does not.
        if current_user is not None and not _is(current_user, UserRole.CLIENT):
            raise ClientOnlyException

        today = self._clock.today()  # in Europe/Podgorica (ADR-020)
        if data.event_date <= today:
            raise RequestRuleException("eventDate", "The event date must be after today")
        if data.preferred_meeting_date <= today:
            raise RequestRuleException(
                "preferredMeetingDate", "The meeting date must be after today"
            )

        if data.package_id is not None:
            package = self._package_repository.get_by_id(data.package_id, ALL_PACKAGE_STATUSES)
            # A draft is as unknown to the public as a missing id; an archived package was public.
            if package is None or package.status == PackageStatus.DRAFT:
                raise PackageNotFoundException
            if package.status == PackageStatus.ARCHIVED:
                raise PackageNotAvailableException
            if data.event_type != package.event_type:
                raise RequestRuleException("eventType", "The event type must match the package")
            if not package.min_guests <= data.guest_count <= package.max_guests:
                raise RequestRuleException(
                    "guestCount",
                    f"This package is designed for {package.min_guests}-{package.max_guests} guests",
                )

        request = EventRequest(
            # From the token, never the body; None for a guest (ADR-006).
            client_id=current_user.id if current_user is not None else None,
            package_id=data.package_id,
            event_type=data.event_type,
            event_date=data.event_date,
            preferred_meeting_date=data.preferred_meeting_date,
            preferred_meeting_time=data.preferred_meeting_time,
            guest_count=data.guest_count,
            location=data.location,
            budget=data.budget,
            contact_name=data.contact_name,
            contact_email=data.contact_email.lower(),
            contact_phone=data.contact_phone,
            message=data.message,
            privacy_consent=data.privacy_consent,
            status=RequestStatus.PENDING,
        )
        request = self._request_repository.add(request)
        return _sender_response(request, NotificationSchema())

    def list(
        self,
        filters: RequestFilters,
        pagination_params: PaginationParams,
        current_user: CurrentUser,
    ) -> Page[EventRequestResponseSchema]:
        if _is(current_user, UserRole.ORGANIZER):
            page = self._request_repository.get_all(filters, None, pagination_params)
            items: list[EventRequestResponseSchema] = [
                _organizer_response(request) for request in page.items
            ]
        elif _is(current_user, UserRole.CLIENT):
            # Own requests only; searching contacts is an organizer tool.
            own_filters = RequestFilters(
                status=filters.status, event_type=filters.event_type, package_id=filters.package_id
            )
            page = self._request_repository.get_all(own_filters, current_user.id, pagination_params)
            items = [_sender_response(request, None) for request in page.items]
        else:
            raise RoleNotAllowedException  # staff: no access to requests (contact data)
        return Page(total=page.total, items=items, pages=page.pages)

    def get(self, request_id: int, current_user: CurrentUser) -> EventRequestResponseSchema:
        if _is(current_user, UserRole.ORGANIZER):
            return _organizer_response(self._get_or_raise(request_id, None))
        if _is(current_user, UserRole.CLIENT):
            # Someone else's request is a 404, exactly like an unknown id.
            return _sender_response(self._get_or_raise(request_id, current_user.id), None)
        raise RoleNotAllowedException

    def update_status(
        self, request_id: int, data: RequestStatusUpdateSchema, current_user: CurrentUser
    ) -> EventRequestOrganizerResponseSchema:
        _ensure_organizer(current_user)
        request = self._get_or_raise(request_id, None)
        current = RequestStatus(request.status)
        if data.status not in ALLOWED_TRANSITIONS[current]:
            raise InvalidStatusTransitionException(current, data.status)
        note = data.organizer_note or None
        if data.status in NOTE_REQUIRED and note is None:
            raise RequestRuleException("organizerNote", "A note for the client is required")
        request.status = data.status
        if note is not None:
            request.organizer_note = note
        request.status_changed_at = func.now()  # SQL time, reloaded after flush
        request.updated_at = func.now()
        return self._flush_and_respond(request)

    def set_color(
        self, request_id: int, data: RequestColorUpdateSchema, current_user: CurrentUser
    ) -> EventRequestOrganizerResponseSchema:
        _ensure_organizer(current_user)
        request = self._get_or_raise(request_id, None)
        request.planning_color = data.color
        request.updated_at = func.now()
        return self._flush_and_respond(request)

    def mark_seen(
        self, request_id: int, current_user: CurrentUser
    ) -> EventRequestOrganizerResponseSchema:
        _ensure_organizer(current_user)
        request = self._get_or_raise(request_id, None)
        if request.seen_by_organizer_at is None:  # idempotent: the first opening is kept
            request.seen_by_organizer_at = func.now()
        return self._flush_and_respond(request)

    def _get_or_raise(self, request_id: int, client_id: int | None) -> EventRequest:
        request = self._request_repository.get_by_id(request_id, client_id)
        if request is None:
            raise RequestNotFoundException
        return request

    def _flush_and_respond(self, request: EventRequest) -> EventRequestOrganizerResponseSchema:
        self._request_repository.flush()
        return _organizer_response(request)
