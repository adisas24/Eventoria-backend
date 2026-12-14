from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import TIMESTAMP, CheckConstraint, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base

if TYPE_CHECKING:
    from app.tasks.models.task_report_attachment import TaskReportAttachment
    from app.users.models.user import User


class TaskReport(Base):
    """A staff member's written report on their task."""

    __tablename__ = "task_reports"
    __table_args__ = (
        CheckConstraint("length(body) >= 2 AND length(body) <= 4000", name="body_length"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # RESTRICT: a task with reports cannot be deleted, so no report is ever lost or orphaned; the
    # service turns the refused delete into 409 task_has_reports (ADR-007).
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id", ondelete="RESTRICT"), index=True)
    # From the token, never the body (ADR-006); users are never deleted (ADR-019).
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), index=True
    )

    author: Mapped[User] = relationship("User")
    # Read-only from the report's side; attachments are added through their own repository.
    attachments: Mapped[list[TaskReportAttachment]] = relationship(
        "TaskReportAttachment", order_by="TaskReportAttachment.id", viewonly=True
    )
