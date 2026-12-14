from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Path, Query, status

from app.auth.schemas.auth import CurrentUser
from app.database.session_handler import DBAPIRouter
from app.deps import get_current_user, get_di_entity, get_optional_user
from app.packages.models.event_package import EventType
from app.requests.models.event_request import RequestStatus
from app.requests.repositories.event_request import RequestFilters
from app.requests.schemas.event_request import (
    EventRequestCreateRequestSchema,
    EventRequestOrganizerResponseSchema,
    EventRequestResponseSchema,
    RequestColorUpdateSchema,
    RequestStatusUpdateSchema,
)
from app.requests.services.event_request import IEventRequestService
from app.utils.pagination import Page, PaginationParams, get_pagination_params

router = DBAPIRouter(prefix="/requests")

# Organizers get the organizer shape, everyone else the sender shape; declaring both (organizer first)
# keeps FastAPI's response filtering from dropping the organizer-only fields.
RequestView = EventRequestOrganizerResponseSchema | EventRequestResponseSchema
RequestId = Annotated[int, Path(ge=1, le=2_147_483_647, alias="requestId")]
RequestService = Annotated[IEventRequestService, Depends(get_di_entity(IEventRequestService))]


def get_request_filters(
    status_filter: Annotated[RequestStatus | None, Query(alias="status")] = None,
    event_type: Annotated[EventType | None, Query(alias="eventType")] = None,
    package_id: Annotated[int | None, Query(alias="packageId", ge=1, le=2_147_483_647)] = None,
    search: Annotated[str, Query(max_length=80)] = "",
) -> RequestFilters:
    return RequestFilters(
        status=status_filter, event_type=event_type, package_id=package_id, search=search
    )


@router.post(
    path="",
    status_code=status.HTTP_201_CREATED,
    summary="Send an event request (guest or client)",
)
def create_request(
    data: EventRequestCreateRequestSchema,
    # Optional: a guest sends without a token; a bad token is 401, never a silent guest (P2).
    current_user: Annotated[CurrentUser | None, Depends(get_optional_user)],
    request_service: RequestService,
) -> EventRequestResponseSchema:
    return request_service.create(data=data, current_user=current_user)


@router.get(
    path="",
    summary="List requests",
    description="Organizers see all requests; clients see only their own.",
)
def get_requests(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    request_service: RequestService,
    filters: Annotated[RequestFilters, Depends(get_request_filters)],
    pagination_params: Annotated[PaginationParams, Depends(get_pagination_params)],
) -> Page[RequestView]:
    return request_service.list(
        filters=filters, pagination_params=pagination_params, current_user=current_user
    )


@router.get(path="/{requestId}", summary="Get request (owner or organizer)")
def get_request(
    request_id: RequestId,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    request_service: RequestService,
) -> RequestView:
    return request_service.get(request_id=request_id, current_user=current_user)


@router.patch(path="/{requestId}/status", summary="Change request status (organizer only)")
def update_request_status(
    request_id: RequestId,
    data: RequestStatusUpdateSchema,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    request_service: RequestService,
) -> EventRequestOrganizerResponseSchema:
    return request_service.update_status(
        request_id=request_id, data=data, current_user=current_user
    )


@router.patch(path="/{requestId}/color", summary="Set the planning colour (organizer only)")
def set_request_color(
    request_id: RequestId,
    data: RequestColorUpdateSchema,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    request_service: RequestService,
) -> EventRequestOrganizerResponseSchema:
    return request_service.set_color(request_id=request_id, data=data, current_user=current_user)


@router.post(path="/{requestId}/seen", summary="Mark as read (organizer only)")
def mark_request_seen(
    request_id: RequestId,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    request_service: RequestService,
) -> EventRequestOrganizerResponseSchema:
    return request_service.mark_seen(request_id=request_id, current_user=current_user)
