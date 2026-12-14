from __future__ import annotations

from datetime import date
from typing import Protocol

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import selectinload

from app.database.session_factory import ISessionFactory
from app.requests.models.event_request import EventRequest, RequestStatus
from app.tasks.models.task import Task
from app.users.models.user import User, UserRole
from app.utils.di import inject


class IPlanningRepository(Protocol):
    def get_request(self, request_id: int) -> EventRequest | None: ...

    def get_staff_member(self, user_id: int) -> User | None: ...

    def get_marker_requests(
        self, start: date, end: date, with_meetings: bool, assignee_id: int | None
    ) -> list[EventRequest]: ...

    def get_open_requests(self) -> list[EventRequest]: ...

    def get_staff(self) -> list[User]: ...


@inject(alias=IPlanningRepository)
class PlanningRepository(IPlanningRepository):
    """Reads the requests and staff accounts that tasks and the planning board refer to."""

    def __init__(self, session_factory: ISessionFactory) -> None:
        self._session_factory = session_factory

    def get_request(self, request_id: int) -> EventRequest | None:
        return self._session_factory().get(EventRequest, request_id)

    def get_staff_member(self, user_id: int) -> User | None:
        db = self._session_factory()
        query = select(User).where(User.id == user_id, User.role == UserRole.STAFF)
        return db.scalar(query)

    def get_marker_requests(
        self, start: date, end: date, with_meetings: bool, assignee_id: int | None
    ) -> list[EventRequest]:
        db = self._session_factory()
        in_range = and_(EventRequest.event_date >= start, EventRequest.event_date <= end)
        if with_meetings:
            in_range = or_(
                in_range,
                and_(
                    EventRequest.preferred_meeting_date >= start,
                    EventRequest.preferred_meeting_date <= end,
                ),
            )
        query = select(EventRequest).where(EventRequest.status != RequestStatus.REJECTED, in_range)
        # Staff see the D-DAYs of the events they have a task for, and nothing else.
        if assignee_id is not None:
            query = query.where(
                EventRequest.id.in_(select(Task.request_id).where(Task.assignee_id == assignee_id))
            )
        query = query.options(selectinload(EventRequest.package)).order_by(EventRequest.id)
        return list(db.scalars(query))

    def get_open_requests(self) -> list[EventRequest]:
        db = self._session_factory()
        query = (
            select(EventRequest)
            .where(EventRequest.status != RequestStatus.REJECTED)
            .options(selectinload(EventRequest.package))
            .order_by(EventRequest.event_date, EventRequest.id)
        )
        return list(db.scalars(query))

    def get_staff(self) -> list[User]:
        db = self._session_factory()
        query = select(User).where(User.role == UserRole.STAFF).order_by(User.display_name, User.id)
        return list(db.scalars(query))
