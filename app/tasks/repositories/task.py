from __future__ import annotations

from datetime import date
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.sql import Select

from app.database.session_factory import ISessionFactory
from app.requests.models.event_request import EventRequest
from app.tasks.models.task import Task
from app.tasks.models.task_report import TaskReport
from app.utils.di import inject


class ITaskRepository(Protocol):
    def get_by_id(self, task_id: int, assignee_id: int | None) -> Task | None: ...

    def get_in_range(self, start: date, end: date, assignee_id: int | None) -> list[Task]: ...

    def add(self, task: Task) -> Task: ...

    def save(self, task: Task) -> Task: ...

    def delete(self, task: Task) -> None: ...

    def get_reports(self, task_id: int) -> list[TaskReport]: ...

    def add_report(self, report: TaskReport) -> TaskReport: ...


def _with_request(query: Select[Task]) -> Select[Task]:
    # Request (with its package) and assignee for every row in a fixed number of queries (/check-n1).
    return query.options(
        selectinload(Task.request).selectinload(EventRequest.package),
        selectinload(Task.assignee),
    )


@inject(alias=ITaskRepository)
class TaskRepository(ITaskRepository):
    def __init__(self, session_factory: ISessionFactory) -> None:
        self._session_factory = session_factory

    def get_by_id(self, task_id: int, assignee_id: int | None) -> Task | None:
        db = self._session_factory()
        # With assignee_id, another staff member's task and an unknown id are the same None (404).
        query = select(Task).where(Task.id == task_id)
        if assignee_id is not None:
            query = query.where(Task.assignee_id == assignee_id)
        return db.scalar(_with_request(query))

    def get_in_range(self, start: date, end: date, assignee_id: int | None) -> list[Task]:
        db = self._session_factory()
        query = select(Task).where(Task.date >= start, Task.date <= end)
        if assignee_id is not None:
            query = query.where(Task.assignee_id == assignee_id)
        query = _with_request(query).order_by(
            Task.date, Task.start_time.is_(None), Task.start_time, Task.id
        )
        return list(db.scalars(query))

    def add(self, task: Task) -> Task:
        db = self._session_factory()
        db.add(task)
        return self.save(task)

    def save(self, task: Task) -> Task:
        db = self._session_factory()
        db.flush()  # the endpoint's session handler commits
        # Reload server values (timestamps) and the request/assignee, which may have changed.
        db.refresh(task)
        return task

    def delete(self, task: Task) -> None:
        db = self._session_factory()
        db.delete(task)
        db.flush()  # a report's RESTRICT foreign key raises IntegrityError here

    def get_reports(self, task_id: int) -> list[TaskReport]:
        db = self._session_factory()
        query = (
            select(TaskReport)
            .where(TaskReport.task_id == task_id)
            .options(selectinload(TaskReport.author), selectinload(TaskReport.attachments))
            .order_by(TaskReport.created_at.desc(), TaskReport.id.desc())
        )
        return list(db.scalars(query))

    def add_report(self, report: TaskReport) -> TaskReport:
        db = self._session_factory()
        db.add(report)
        db.flush()
        db.refresh(report, ["created_at", "author", "attachments"])
        return report
