from __future__ import annotations

from typing import Protocol

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.auth.exceptions.auth import (
    OrganizerOnlyException,
    RoleNotAllowedException,
    StaffOnlyException,
)
from app.auth.schemas.auth import CurrentUser
from app.requests.models.event_request import EventRequest, RequestStatus
from app.tasks.exceptions.task import (
    TaskHasReportsException,
    TaskNotFoundException,
    TaskRuleException,
)
from app.tasks.models.task import Task
from app.tasks.models.task_report import TaskReport
from app.tasks.repositories.planning import IPlanningRepository
from app.tasks.repositories.task import ITaskRepository
from app.tasks.schemas.task import (
    EVENT_TYPE_LABELS,
    TaskCreateRequestSchema,
    TaskReportAttachmentResponseSchema,
    TaskReportCreateRequestSchema,
    TaskReportResponseSchema,
    TaskResponseSchema,
    TaskStatusUpdateSchema,
    TaskUpdateRequestSchema,
)
from app.users.models.user import UserRole
from app.utils.di import inject


class ITaskService(Protocol):
    def get(self, task_id: int, current_user: CurrentUser) -> TaskResponseSchema: ...

    def create(
        self, data: TaskCreateRequestSchema, current_user: CurrentUser
    ) -> TaskResponseSchema: ...

    def update(
        self, task_id: int, data: TaskUpdateRequestSchema, current_user: CurrentUser
    ) -> TaskResponseSchema: ...

    def set_status(
        self, task_id: int, data: TaskStatusUpdateSchema, current_user: CurrentUser
    ) -> TaskResponseSchema: ...

    def delete(self, task_id: int, current_user: CurrentUser) -> None: ...

    def list_reports(
        self, task_id: int, current_user: CurrentUser
    ) -> list[TaskReportResponseSchema]: ...

    def add_report(
        self, task_id: int, data: TaskReportCreateRequestSchema, current_user: CurrentUser
    ) -> TaskReportResponseSchema: ...


def is_role(current_user: CurrentUser, role: UserRole) -> bool:
    # Allow-list: name the role that may, never the ones that may not.
    return current_user.role == role


def team_scope(current_user: CurrentUser) -> int | None:
    """None for an organizer (every task); the staff member's id (their tasks only); clients: 403."""
    if is_role(current_user, UserRole.ORGANIZER):
        return None
    if is_role(current_user, UserRole.STAFF):
        return current_user.id
    raise RoleNotAllowedException


def event_label(request: EventRequest) -> str:
    if request.package is not None:
        return request.package.title
    return f"{EVENT_TYPE_LABELS[request.event_type]} (custom)"


def task_view(task: Task) -> TaskResponseSchema:
    request = task.request
    return TaskResponseSchema.model_validate(
        {
            "id": task.id,
            "request_id": task.request_id,
            "title": task.title,
            "description": task.description,
            "date": task.date,
            "start_time": task.start_time,
            "duration_hours": task.duration_hours,
            "assignee_id": task.assignee_id,
            "assignee_name": task.assignee.display_name,
            "status": task.status,
            "notes": task.notes,
            "color": request.planning_color,
            "client_contact_id": None,
            # The request's own contact snapshot: no email or phone, only the name (ADR-021).
            "client_name": request.contact_name,
            "event_label": event_label(request),
            "event_date": request.event_date,
            "request_status": request.status,
            "created_at": task.created_at,
            "updated_at": task.updated_at,
        }
    )


def _report_view(report: TaskReport) -> TaskReportResponseSchema:
    return TaskReportResponseSchema(
        id=report.id,
        task_id=report.task_id,
        title=report.title,
        body=report.body,
        author_id=report.author_id,
        author_name=report.author.display_name,
        created_at=report.created_at,
        attachments=[
            TaskReportAttachmentResponseSchema.model_validate(attachment)
            for attachment in report.attachments
        ],
    )


def _ensure_organizer(current_user: CurrentUser) -> None:
    # Before any lookup, so a non-organizer gets 403 for every id and cannot probe them.
    if not is_role(current_user, UserRole.ORGANIZER):
        raise OrganizerOnlyException


@inject(alias=ITaskService)
class TaskService(ITaskService):
    def __init__(
        self, task_repository: ITaskRepository, planning_repository: IPlanningRepository
    ) -> None:
        self._task_repository = task_repository
        self._planning_repository = planning_repository

    def get(self, task_id: int, current_user: CurrentUser) -> TaskResponseSchema:
        return task_view(self._get_or_raise(task_id, team_scope(current_user)))

    def create(
        self, data: TaskCreateRequestSchema, current_user: CurrentUser
    ) -> TaskResponseSchema:
        _ensure_organizer(current_user)
        self._check_request(data.request_id)
        self._check_assignee(data.assignee_id)
        task = Task(
            request_id=data.request_id,
            assignee_id=data.assignee_id,
            title=data.title,
            description=data.description,
            notes=data.notes,
            date=data.date,
            start_time=data.start_time,
            duration_hours=data.duration_hours,
            status=data.status,
        )
        return task_view(self._task_repository.add(task))

    def update(
        self, task_id: int, data: TaskUpdateRequestSchema, current_user: CurrentUser
    ) -> TaskResponseSchema:
        _ensure_organizer(current_user)
        task = self._get_or_raise(task_id, None)
        changes = data.model_dump(exclude_unset=True)
        # Moving a task to another request needs an open one; a task whose request was rejected later
        # stays editable (the frontend sends the unchanged requestId with every edit).
        if "request_id" in changes and changes["request_id"] != task.request_id:
            self._check_request(changes["request_id"])
        # The same for a new assignee: the unchanged one is not re-checked, so an edit never fails on
        # an assignee who stopped being staff after the task was given to them.
        if "assignee_id" in changes and changes["assignee_id"] != task.assignee_id:
            self._check_assignee(changes["assignee_id"])
        for field, value in changes.items():
            setattr(task, field, value)
        task.updated_at = func.now()
        return task_view(self._task_repository.save(task))

    def set_status(
        self, task_id: int, data: TaskStatusUpdateSchema, current_user: CurrentUser
    ) -> TaskResponseSchema:
        # The organizer, or the staff member it is assigned to; anyone else's task is a 404.
        task = self._get_or_raise(task_id, team_scope(current_user))
        task.status = data.status
        task.updated_at = func.now()
        return task_view(self._task_repository.save(task))

    def delete(self, task_id: int, current_user: CurrentUser) -> None:
        _ensure_organizer(current_user)
        task = self._get_or_raise(task_id, None)
        try:
            self._task_repository.delete(task)
        except IntegrityError as e:
            # The reports' RESTRICT foreign key decides, not a count before the delete (ADR-007).
            raise TaskHasReportsException from e

    def list_reports(
        self, task_id: int, current_user: CurrentUser
    ) -> list[TaskReportResponseSchema]:
        task = self._get_or_raise(task_id, team_scope(current_user))
        return [_report_view(report) for report in self._task_repository.get_reports(task.id)]

    def add_report(
        self, task_id: int, data: TaskReportCreateRequestSchema, current_user: CurrentUser
    ) -> TaskReportResponseSchema:
        # Only the assigned staff member writes reports: role first (403 for every id), then their
        # own tasks only (anyone else's is a 404).
        if not is_role(current_user, UserRole.STAFF):
            raise StaffOnlyException
        task = self._get_or_raise(task_id, current_user.id)
        report = TaskReport(
            task_id=task.id,
            author_id=current_user.id,  # from the token, never the body (ADR-006)
            title=f"Task report: {task.title}"[:120],
            body=data.body,
        )
        return _report_view(self._task_repository.add_report(report))

    def _get_or_raise(self, task_id: int, assignee_id: int | None) -> Task:
        task = self._task_repository.get_by_id(task_id, assignee_id)
        if task is None:
            raise TaskNotFoundException
        return task

    def _check_request(self, request_id: int) -> None:
        request = self._planning_repository.get_request(request_id)
        if request is None:
            raise TaskRuleException("requestId", "Please choose an event request")
        if request.status == RequestStatus.REJECTED:
            raise TaskRuleException("requestId", "Tasks cannot be added to a rejected request")

    def _check_assignee(self, assignee_id: int) -> None:
        if self._planning_repository.get_staff_member(assignee_id) is None:
            raise TaskRuleException("assigneeId", "Please assign a staff member")
