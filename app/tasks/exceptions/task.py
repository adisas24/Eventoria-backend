from __future__ import annotations

from app.utils.exceptions import ConflictException, NotFoundException, UnprocessableException


class TaskNotFoundException(NotFoundException):
    """Also for another staff member's task: it is 404, not 403, so ids cannot be probed."""

    def __init__(self) -> None:
        super().__init__(message="Task not found", code="task_not_found")


class TaskHasReportsException(ConflictException):
    """Reports are only reachable through their task, so a task with reports is never deleted."""

    def __init__(self) -> None:
        super().__init__(
            message="This task has reports and cannot be deleted", code="task_has_reports"
        )


class ReportNotFoundException(NotFoundException):
    def __init__(self) -> None:
        super().__init__(message="Report not found", code="report_not_found")


class AttachmentNotFoundException(NotFoundException):
    def __init__(self) -> None:
        super().__init__(message="Attachment not found", code="attachment_not_found")


class TooManyAttachmentsException(ConflictException):
    def __init__(self, limit: int) -> None:
        super().__init__(
            message=f"A report can have at most {limit} attachments", code="too_many_attachments"
        )


class TaskRuleException(UnprocessableException):
    """A rule that needs stored data (the request, the assignee) or several inputs, keyed by field."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(
            message="Validation failed", code="validation_error", field_errors={field: message}
        )
