from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import TIMESTAMP, CheckConstraint, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base

if TYPE_CHECKING:
    from app.listings.models.listing import Listing


class UserRole(StrEnum):
    CLIENT = "CLIENT"
    STAFF = "STAFF"
    ORGANIZER = "ORGANIZER"


_ROLE_LIST = ", ".join(f"'{role.value}'" for role in UserRole)


class User(Base):
    __tablename__ = "users"
    # Only the three roles can ever be stored, whichever code writes the row (ADR-007).
    __table_args__ = (CheckConstraint(f"role IN ({_ROLE_LIST})", name="role_known"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(128))
    display_name: Mapped[str] = mapped_column(String(60))
    # Never taken from a request body: `register` always creates a CLIENT; team roles are provisioned
    # server-side only. The server default keeps existing rows valid when the column is added.
    role: Mapped[str] = mapped_column(
        String(20), default=UserRole.CLIENT, server_default=UserRole.CLIENT.value
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )

    # One-to-many: User -> Listing. Deleting a user deletes their listings (ON DELETE CASCADE).
    listings: Mapped[list[Listing]] = relationship(
        "Listing", back_populates="owner", cascade="all, delete-orphan", passive_deletes=True
    )
