from __future__ import annotations

from typing import Annotated

from fastapi import Depends, File, Path, UploadFile, status
from fastapi.responses import FileResponse

from app.auth.schemas.auth import CurrentUser
from app.database.session_handler import DBAPIRouter
from app.deps import get_current_user, get_di_entity
from app.tasks.models.task_report_attachment import MAX_ATTACHMENT_BYTES
from app.tasks.schemas.task import TaskReportAttachmentResponseSchema
from app.tasks.services.attachment import IAttachmentService

router = DBAPIRouter(prefix="/tasks")

TaskId = Annotated[int, Path(ge=1, le=2_147_483_647, alias="taskId")]
ReportId = Annotated[int, Path(ge=1, le=2_147_483_647, alias="reportId")]
AttachmentId = Annotated[int, Path(ge=1, le=2_147_483_647, alias="attachmentId")]
AttachmentService = Annotated[IAttachmentService, Depends(get_di_entity(IAttachmentService))]
User = Annotated[CurrentUser, Depends(get_current_user)]


@router.post(
    path="/{taskId}/reports/{reportId}/attachments",
    status_code=status.HTTP_201_CREATED,
    summary="Attach a file to a task report (the assigned staff member only)",
    description="One file per request: JPG, PNG, WebP, PDF or DOCX, at most 10 MB, at most 5 per report.",
)
def add_report_attachment(
    task_id: TaskId,
    report_id: ReportId,
    file: Annotated[UploadFile, File()],
    current_user: User,
    attachment_service: AttachmentService,
) -> TaskReportAttachmentResponseSchema:
    # Read one byte past the limit: enough to refuse a larger file without loading all of it.
    data = file.file.read(MAX_ATTACHMENT_BYTES + 1)
    return attachment_service.add(
        task_id=task_id,
        report_id=report_id,
        filename=file.filename,
        data=data,
        current_user=current_user,
    )


@router.get(
    path="/{taskId}/reports/{reportId}/attachments/{attachmentId}",
    summary="Download a report attachment (organizer or the assigned staff member)",
    response_class=FileResponse,
)
def download_report_attachment(
    task_id: TaskId,
    report_id: ReportId,
    attachment_id: AttachmentId,
    current_user: User,
    attachment_service: AttachmentService,
) -> FileResponse:
    attachment = attachment_service.open(
        task_id=task_id, report_id=report_id, attachment_id=attachment_id, current_user=current_user
    )
    return FileResponse(
        attachment.path,
        media_type=attachment.content_type,
        filename=attachment.original_name,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )
