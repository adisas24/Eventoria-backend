from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import or_, select
from sqlalchemy.orm import selectinload
from sqlalchemy.sql import Select

from app.database.session_factory import ISessionFactory
from app.packages.models.event_package import EventType
from app.requests.models.event_request import EventRequest, RequestStatus
from app.utils.di import inject
from app.utils.pagination import Page, PaginationParams, paginate


@dataclass(frozen=True)
class RequestFilters:
    status: RequestStatus | None = None
    event_type: EventType | None = None
    package_id: int | None = None
    search: str = ""  # contact name or email; honoured for organizers only (the service decides)


class IEventRequestRepository(Protocol):
    def get_all(
        self, filters: RequestFilters, client_id: int | None, pagination_params: PaginationParams
    ) -> Page[EventRequest]: ...

    def get_by_id(self, request_id: int, client_id: int | None) -> EventRequest | None: ...

    def add(self, request: EventRequest) -> EventRequest: ...

    def flush(self) -> None: ...


def _with_summaries(query: Select[EventRequest]) -> Select[EventRequest]:
    # Package and client summaries for every row in a fixed number of queries (/check-n1).
    return query.options(selectinload(EventRequest.package), selectinload(EventRequest.client))


@inject(alias=IEventRequestRepository)
class EventRequestRepository(IEventRequestRepository):
    def __init__(self, session_factory: ISessionFactory) -> None:
        self._session_factory = session_factory

    def get_all(
        self, filters: RequestFilters, client_id: int | None, pagination_params: PaginationParams
    ) -> Page[EventRequest]:
        db = self._session_factory()
        query = select(EventRequest)
        # A client's own requests only: part of the query, so the total never counts anyone else's.
        if client_id is not None:
            query = query.where(EventRequest.client_id == client_id)
        if filters.status is not None:
            query = query.where(EventRequest.status == filters.status)
        if filters.event_type is not None:
            query = query.where(EventRequest.event_type == filters.event_type)
        if filters.package_id is not None:
            query = query.where(EventRequest.package_id == filters.package_id)
        if filters.search:
            query = query.where(
                or_(
                    EventRequest.contact_name.icontains(filters.search, autoescape=True),
                    EventRequest.contact_email.icontains(filters.search, autoescape=True),
                )
            )
        query = _with_summaries(query).order_by(
            EventRequest.created_at.desc(), EventRequest.id.desc()
        )
        return paginate(query=query, pagination_params=pagination_params, db=db)

    def get_by_id(self, request_id: int, client_id: int | None) -> EventRequest | None:
        db = self._session_factory()
        # With client_id, someone else's request and an unknown id are the same None (the same 404).
        query = select(EventRequest).where(EventRequest.id == request_id)
        if client_id is not None:
            query = query.where(EventRequest.client_id == client_id)
        return db.scalar(_with_summaries(query))

    def add(self, request: EventRequest) -> EventRequest:
        db = self._session_factory()
        db.add(request)
        db.flush()  # assigns id and the server defaults; the endpoint's session handler commits
        db.refresh(request, ["package", "client"])
        return request

    def flush(self) -> None:
        self._session_factory().flush()
