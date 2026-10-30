from __future__ import annotations

import datetime as dt
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import TIMESTAMP, CheckConstraint, Date, ForeignKey, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base

if TYPE_CHECKING:
    from app.requests.models.event_request import EventRequest
    from app.users.models.user import User


class TaskStatus(StrEnum):
    TODO = "TODO"
    IN_PROGRESS = "IN_PROGRESS"
    DONE = "DONE"


_STATUS_LIST = ", ".join(f"'{status.value}'" for status in TaskStatus)


class Task(Base):
    __tablename__ = "tasks"
    # What holds for every row is a named constraint (ADR-007); the rest (the request is not rejected,
    # the assignee is STAFF) depends on other rows and is checked by the service.
    __table_args__ = (
        CheckConstraint(f"status IN ({_STATUS_LIST})", name="status_known"),
        CheckConstraint("duration_hours >= 0.5 AND duration_hours <= 24", name="duration_range"),
        CheckConstraint(
            "duration_hours * 2 = CAST(duration_hours * 2 AS INTEGER)", name="duration_half_hours"
        ),
        CheckConstraint("start_time IS NULL OR length(start_time) = 5", name="start_time_hh_mm"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Requests and users are never deleted (ADR-019).
    request_id: Mapped[int] = mapped_column(
        ForeignKey("event_requests.id", ondelete="RESTRICT"), index=True
    )
    assignee_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    # A calendar day in Europe/Podgorica and a local wall time on it (ADR-020).
    date: Mapped[dt.date] = mapped_column(Date, index=True)
    start_time: Mapped[str | None] = mapped_column(String(5))
    duration_hours: Mapped[Decimal] = mapped_column(Numeric(3, 1))
    status: Mapped[str] = mapped_column(
        String(20), default=TaskStatus.TODO, server_default=TaskStatus.TODO.value
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )

    request: Mapped[EventRequest] = relationship("EventRequest")
    assignee: Mapped[User] = relationship("User")
