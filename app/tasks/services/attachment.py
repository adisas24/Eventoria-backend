from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.auth.exceptions.auth import StaffOnlyException
from app.auth.schemas.auth import CurrentUser
from app.tasks.exceptions.task import (
    AttachmentNotFoundException,
    ReportNotFoundException,
    TaskNotFoundException,
    TaskRuleException,
    TooManyAttachmentsException,
)
from app.tasks.models.task_report_attachment import (
    MAX_ATTACHMENT_BYTES,
    MAX_ATTACHMENTS_PER_REPORT,
    TaskReportAttachment,
)
from app.tasks.repositories.attachment import IAttachmentRepository
from app.tasks.repositories.task import ITaskRepository
from app.tasks.schemas.task import TaskReportAttachmentResponseSchema
from app.tasks.services.storage import IAttachmentStorage, detect_content_type, safe_display_name
from app.tasks.services.task import is_role, team_scope
from app.users.models.user import UserRole
from app.utils.di import inject


@dataclass(frozen=True)
class AttachmentFile:
    path: Path
    content_type: str
    original_name: str


class IAttachmentService(Protocol):
    def add(
        self,
        task_id: int,
        report_id: int,
        filename: str | None,
        data: bytes,
        current_user: CurrentUser,
    ) -> TaskReportAttachmentResponseSchema: ...

    def open(
        self, task_id: int, report_id: int, attachment_id: int, current_user: CurrentUser
    ) -> AttachmentFile: ...


@inject(alias=IAttachmentService)
class AttachmentService(IAttachmentService):
    def __init__(
        self,
        task_repository: ITaskRepository,
        attachment_repository: IAttachmentRepository,
        storage: IAttachmentStorage,
    ) -> None:
        self._task_repository = task_repository
        self._attachment_repository = attachment_repository
        self._storage = storage

    def add(
        self,
        task_id: int,
        report_id: int,
        filename: str | None,
        data: bytes,
        current_user: CurrentUser,
    ) -> TaskReportAttachmentResponseSchema:
        # Like writing a report: the assigned staff member only (role first, then their own tasks).
        if not is_role(current_user, UserRole.STAFF):
            raise StaffOnlyException
        if self._task_repository.get_by_id(task_id, current_user.id) is None:
            raise TaskNotFoundException
        if self._attachment_repository.get_report(task_id, report_id) is None:
            raise ReportNotFoundException
        if not data:
            raise TaskRuleException("file", "The file is empty")
        if len(data) > MAX_ATTACHMENT_BYTES:
            raise TaskRuleException("file", "The file is larger than 10 MB")
        content_type = detect_content_type(data)
        if content_type is None:
            raise TaskRuleException("file", "Only JPG, PNG, WebP, PDF and DOCX files are allowed")
        if self._attachment_repository.count_for_report(report_id) >= MAX_ATTACHMENTS_PER_REPORT:
            raise TooManyAttachmentsException(MAX_ATTACHMENTS_PER_REPORT)

        storage_name = self._storage.save(data, content_type)
        try:
            attachment = self._attachment_repository.add(
                TaskReportAttachment(
                    report_id=report_id,
                    task_id=task_id,
                    uploader_id=current_user.id,  # from the token (ADR-006)
                    original_name=safe_display_name(filename),
                    content_type=content_type,
                    size_bytes=len(data),
                    storage_name=storage_name,
                )
            )
        except Exception:
            self._storage.delete(storage_name)  # no file without its row
            raise
        return TaskReportAttachmentResponseSchema.model_validate(attachment)

    def open(
        self, task_id: int, report_id: int, attachment_id: int, current_user: CurrentUser
    ) -> AttachmentFile:
        # Whoever may read the task's reports: the organizer, or the assigned staff member (else 404).
        if self._task_repository.get_by_id(task_id, team_scope(current_user)) is None:
            raise TaskNotFoundException
        attachment = self._attachment_repository.get(task_id, report_id, attachment_id)
        if attachment is None:
            raise AttachmentNotFoundException
        path = self._storage.path(attachment.storage_name)
        if not path.is_file():
            raise AttachmentNotFoundException
        return AttachmentFile(path, attachment.content_type, attachment.original_name)
