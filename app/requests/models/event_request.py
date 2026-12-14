from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    TIMESTAMP,
    CheckConstraint,
    Date,
    ForeignKey,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.packages.models.event_package import EventType

if TYPE_CHECKING:
    from app.packages.models.event_package import EventPackage
    from app.users.models.user import User


class RequestStatus(StrEnum):
    PENDING = "PENDING"
    IN_REVIEW = "IN_REVIEW"
    NEEDS_INFO = "NEEDS_INFO"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"


class PlanningColor(StrEnum):
    CHAMPAGNE = "CHAMPAGNE"
    SAGE = "SAGE"
    SKY = "SKY"
    ROSE = "ROSE"
    LAVENDER = "LAVENDER"
    SAND = "SAND"


# Status changes an organizer may make (docs/entities.md "Status flow"); ACCEPTED and REJECTED are final.
ALLOWED_TRANSITIONS: dict[RequestStatus, tuple[RequestStatus, ...]] = {
    RequestStatus.PENDING: (RequestStatus.IN_REVIEW, RequestStatus.REJECTED),
    RequestStatus.IN_REVIEW: (
        RequestStatus.NEEDS_INFO,
        RequestStatus.ACCEPTED,
        RequestStatus.REJECTED,
    ),
    RequestStatus.NEEDS_INFO: (RequestStatus.IN_REVIEW, RequestStatus.REJECTED),
    RequestStatus.ACCEPTED: (),
    RequestStatus.REJECTED: (),
}
# These statuses tell the client something, so they need a note from the organizer.
NOTE_REQUIRED = (RequestStatus.NEEDS_INFO, RequestStatus.REJECTED)
BUDGET_MAX = Decimal(10_000_000)


def _in_list(enum: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum)


class EventRequest(Base):
    __tablename__ = "event_requests"
    # Every rule that holds for every row is a named constraint (ADR-007). "After today" is not one:
    # it depends on the day of the check, so the service checks it with the Podgorica clock (ADR-020).
    __table_args__ = (
        CheckConstraint(f"event_type IN ({_in_list(EventType)})", name="event_type_known"),
        CheckConstraint(f"status IN ({_in_list(RequestStatus)})", name="status_known"),
        CheckConstraint(
            f"planning_color IS NULL OR planning_color IN ({_in_list(PlanningColor)})",
            name="planning_color_known",
        ),
        CheckConstraint("guest_count >= 1 AND guest_count <= 2000", name="guest_count_range"),
        CheckConstraint(
            "budget IS NULL OR (budget >= 0 AND budget <= 10000000)", name="budget_range"
        ),
        CheckConstraint("preferred_meeting_date < event_date", name="meeting_before_event"),
        # IS TRUE works on SQLite and Postgres alike (ADR-003); "= 1" would fail on a Postgres boolean.
        CheckConstraint("privacy_consent IS TRUE", name="privacy_consent_given"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # From the token only, never the body; NULL for a guest. SET NULL: the request keeps its own contact
    # snapshot if an account is ever removed (ADR-019).
    client_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    # Packages are archived, never deleted (ADR-019).
    package_id: Mapped[int | None] = mapped_column(
        ForeignKey("event_packages.id", ondelete="RESTRICT"), index=True
    )
    event_type: Mapped[str] = mapped_column(String(20))
    event_date: Mapped[date] = mapped_column(Date)
    preferred_meeting_date: Mapped[date] = mapped_column(Date)
    # HH:mm, a wall time in Europe/Podgorica (ADR-020); a preference, never a booking. NULL for requests
    # sent before the field existed. Its format is checked by the API schema: a CHECK on this existing
    # table would make SQLite rebuild it, a needless risk for the rows that reference it.
    preferred_meeting_time: Mapped[str | None] = mapped_column(String(5))
    guest_count: Mapped[int]
    location: Mapped[str] = mapped_column(String(120))
    budget: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    # The contact snapshot of this request; never linked to anything by the email alone (ADR-021).
    contact_name: Mapped[str] = mapped_column(String(60))
    contact_email: Mapped[str] = mapped_column(String(254))
    contact_phone: Mapped[str] = mapped_column(String(20))
    message: Mapped[str] = mapped_column(Text, default="", server_default="")
    privacy_consent: Mapped[bool]
    status: Mapped[str] = mapped_column(
        String(20), default=RequestStatus.PENDING, server_default=RequestStatus.PENDING.value
    )
    organizer_note: Mapped[str | None] = mapped_column(Text)
    planning_color: Mapped[str | None] = mapped_column(String(20))
    seen_by_organizer_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    status_changed_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now(), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )

    client: Mapped[User | None] = relationship("User")
    package: Mapped[EventPackage | None] = relationship("EventPackage")
