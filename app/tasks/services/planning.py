from __future__ import annotations

from datetime import date
from typing import Protocol

from app.auth.exceptions.auth import OrganizerOnlyException
from app.auth.schemas.auth import CurrentUser
from app.requests.models.event_request import EventRequest, RequestStatus
from app.tasks.exceptions.task import TaskRuleException
from app.tasks.repositories.planning import IPlanningRepository
from app.tasks.repositories.task import ITaskRepository
from app.tasks.schemas.task import (
    PlanningEmployeeOptionSchema,
    PlanningMarkerSchema,
    PlanningOptionsSchema,
    PlanningRequestOptionSchema,
    PlanningWeekSchema,
)
from app.tasks.services.task import event_label, is_role, task_view, team_scope
from app.users.models.user import UserRole
from app.utils.di import inject

MAX_RANGE_DAYS = 42  # six weeks, both ends counted; the board asks for one week at a time


def _marker(
    request: EventRequest, kind: str, day: date, title: str, tentative: bool
) -> PlanningMarkerSchema:
    return PlanningMarkerSchema.model_validate(
        {
            "key": f"{'dday' if kind == 'D_DAY' else 'meeting'}-{request.id}",
            "kind": kind,
            "request_id": request.id,
            "date": day,
            "title": title,
            "client_name": request.contact_name,  # the request's snapshot (ADR-021)
            "color": request.planning_color,
            "tentative": tentative,
        }
    )


class IPlanningService(Protocol):
    def week(self, start: date, end: date, current_user: CurrentUser) -> PlanningWeekSchema: ...

    def options(self, current_user: CurrentUser) -> PlanningOptionsSchema: ...


@inject(alias=IPlanningService)
class PlanningService(IPlanningService):
    def __init__(
        self, task_repository: ITaskRepository, planning_repository: IPlanningRepository
    ) -> None:
        self._task_repository = task_repository
        self._planning_repository = planning_repository

    def week(self, start: date, end: date, current_user: CurrentUser) -> PlanningWeekSchema:
        assignee_id = team_scope(current_user)  # organizer: everything; staff: their own work
        if end < start:
            raise TaskRuleException("to", "Must not be before from")
        if (end - start).days >= MAX_RANGE_DAYS:
            raise TaskRuleException("to", f"The range is limited to {MAX_RANGE_DAYS} days")

        tasks = self._task_repository.get_in_range(start, end, assignee_id)
        # Markers are derived from requests, never stored. Meetings are the organizer's only.
        with_meetings = assignee_id is None
        markers: list[PlanningMarkerSchema] = []
        for request in self._planning_repository.get_marker_requests(
            start, end, with_meetings, assignee_id
        ):
            label = event_label(request)
            if start <= request.event_date <= end:
                tentative = request.status != RequestStatus.ACCEPTED
                markers.append(
                    _marker(request, "D_DAY", request.event_date, f"D-DAY — {label}", tentative)
                )
            if with_meetings and start <= request.preferred_meeting_date <= end:
                at = f", {request.preferred_meeting_time}" if request.preferred_meeting_time else ""
                title = f"First meeting (preferred{at}) — {label}"
                markers.append(
                    _marker(request, "MEETING", request.preferred_meeting_date, title, True)
                )
        return PlanningWeekSchema(tasks=[task_view(task) for task in tasks], markers=markers)

    def options(self, current_user: CurrentUser) -> PlanningOptionsSchema:
        if not is_role(current_user, UserRole.ORGANIZER):
            raise OrganizerOnlyException
        return PlanningOptionsSchema(
            requests=[
                PlanningRequestOptionSchema.model_validate(
                    {
                        "id": request.id,
                        "label": event_label(request),
                        "client_name": request.contact_name,
                        "color": request.planning_color,
                        "event_date": request.event_date,
                    }
                )
                for request in self._planning_repository.get_open_requests()
            ],
            employees=[
                PlanningEmployeeOptionSchema(id=user.id, name=user.display_name)
                for user in self._planning_repository.get_staff()
            ],
        )
