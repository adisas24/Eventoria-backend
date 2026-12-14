from __future__ import annotations

from typing import Protocol

from sqlalchemy import func, select

from app.database.session_factory import ISessionFactory
from app.tasks.models.task_report import TaskReport
from app.tasks.models.task_report_attachment import TaskReportAttachment
from app.utils.di import inject


class IAttachmentRepository(Protocol):
    def get_report(self, task_id: int, report_id: int) -> TaskReport | None: ...

    def count_for_report(self, report_id: int) -> int: ...

    def add(self, attachment: TaskReportAttachment) -> TaskReportAttachment: ...

    def get(
        self, task_id: int, report_id: int, attachment_id: int
    ) -> TaskReportAttachment | None: ...


@inject(alias=IAttachmentRepository)
class AttachmentRepository(IAttachmentRepository):
    def __init__(self, session_factory: ISessionFactory) -> None:
        self._session_factory = session_factory

    def get_report(self, task_id: int, report_id: int) -> TaskReport | None:
        # Only a report of this task: another task's report id is the same None (404).
        db = self._session_factory()
        query = select(TaskReport).where(TaskReport.id == report_id, TaskReport.task_id == task_id)
        return db.scalar(query)

    def count_for_report(self, report_id: int) -> int:
        db = self._session_factory()
        query = select(func.count()).where(TaskReportAttachment.report_id == report_id)
        return db.scalar(query) or 0

    def add(self, attachment: TaskReportAttachment) -> TaskReportAttachment:
        db = self._session_factory()
        db.add(attachment)
        db.flush()  # the endpoint's session handler commits
        db.refresh(attachment, ["created_at"])
        return attachment

    def get(self, task_id: int, report_id: int, attachment_id: int) -> TaskReportAttachment | None:
        db = self._session_factory()
        query = select(TaskReportAttachment).where(
            TaskReportAttachment.id == attachment_id,
            TaskReportAttachment.report_id == report_id,
            TaskReportAttachment.task_id == task_id,
        )
        return db.scalar(query)
