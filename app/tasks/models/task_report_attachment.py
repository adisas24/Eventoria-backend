from __future__ import annotations

from datetime import datetime

from sqlalchemy import TIMESTAMP, CheckConstraint, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base

# What a staff member may attach to a report, detected from the file's content (app/tasks/storage.py).
ALLOWED_CONTENT_TYPES = (
    "image/jpeg",
    "image/png",
    "image/webp",
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
)
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENTS_PER_REPORT = 5

_TYPE_LIST = ", ".join(f"'{content_type}'" for content_type in ALLOWED_CONTENT_TYPES)


class TaskReportAttachment(Base):
    """A file attached to a task report. Only metadata is stored here; the bytes are in UPLOAD_DIR."""

    __tablename__ = "task_report_attachments"
    __table_args__ = (
        CheckConstraint(f"content_type IN ({_TYPE_LIST})", name="content_type_allowed"),
        CheckConstraint(
            f"size_bytes >= 1 AND size_bytes <= {MAX_ATTACHMENT_BYTES}", name="size_range"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Reports, tasks and users are never deleted while they have reports (ADR-019, ADR-022).
    report_id: Mapped[int] = mapped_column(
        ForeignKey("task_reports.id", ondelete="RESTRICT"), index=True
    )
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id", ondelete="RESTRICT"), index=True)
    uploader_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    # Display only: the name the file had on the uploader's computer, sanitized.
    original_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int]
    # Server-generated (random hex + extension); the only name ever used on disk.
    storage_name: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )
