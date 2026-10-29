from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    TIMESTAMP,
    CheckConstraint,
    ForeignKey,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.database.base import Base

if TYPE_CHECKING:
    from app.users.models.user import User


class EventType(StrEnum):
    WEDDING = "WEDDING"
    BIRTHDAY = "BIRTHDAY"
    ANNIVERSARY = "ANNIVERSARY"
    CORPORATE = "CORPORATE"
    CHRISTENING = "CHRISTENING"
    PRIVATE = "PRIVATE"


class PackageStatus(StrEnum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    ARCHIVED = "ARCHIVED"


class ExtraUnit(StrEnum):
    PER_EVENT = "PER_EVENT"
    PER_GUEST = "PER_GUEST"


def _in_list(enum: type[StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in enum)


# Every rule that must hold for every row is a named constraint (ADR-007); the schemas give the messages.
class EventPackage(Base):
    __tablename__ = "event_packages"
    __table_args__ = (
        CheckConstraint(f"event_type IN ({_in_list(EventType)})", name="event_type_known"),
        CheckConstraint(f"status IN ({_in_list(PackageStatus)})", name="status_known"),
        CheckConstraint("price_from >= 0 AND price_from <= 99999999.99", name="price_from_range"),
        CheckConstraint(
            "min_guests >= 1 AND min_guests <= max_guests AND max_guests <= 2000",
            name="guests_range",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(80))
    # casefold(title), set by the hook below; unique, so titles are unique case-insensitively (spec A).
    title_key: Mapped[str] = mapped_column(String(240), unique=True)
    summary: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    event_type: Mapped[str] = mapped_column(String(20))
    # Read-only: the sum of the included prices, kept in step by the service (spec D).
    price_from: Mapped[Decimal] = mapped_column(Numeric(10, 2), index=True)
    min_guests: Mapped[int]
    max_guests: Mapped[int]
    cover_image_url: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(
        String(20), default=PackageStatus.DRAFT, server_default=PackageStatus.DRAFT.value
    )
    # Packages outlive the work of the organizer who made them (ADR-019).
    created_by_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )

    created_by: Mapped[User] = relationship("User")
    included_services: Mapped[list[PackageIncludedService]] = relationship(
        "PackageIncludedService",
        order_by="PackageIncludedService.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    extras: Mapped[list[PackageExtra]] = relationship(
        "PackageExtra",
        order_by="PackageExtra.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    gallery_images: Mapped[list[PackageGalleryImage]] = relationship(
        "PackageGalleryImage",
        order_by="PackageGalleryImage.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    @validates("title")
    def _set_title_key(self, _key: str, title: str) -> str:
        # The one place title_key is computed, for the API and the seed alike (ORM assignment only).
        title = title.strip()
        self.title_key = title.casefold()
        return title


class PackageIncludedService(Base):
    __tablename__ = "package_included_services"
    __table_args__ = (
        UniqueConstraint("package_id", "position"),
        CheckConstraint("position >= 0", name="position_not_negative"),
        CheckConstraint("price >= 0 AND price <= 99999999.99", name="price_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    package_id: Mapped[int] = mapped_column(
        ForeignKey("event_packages.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(300), default="", server_default="")
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))


class PackageExtra(Base):
    __tablename__ = "package_extras"
    __table_args__ = (
        UniqueConstraint("package_id", "position"),
        CheckConstraint("position >= 0", name="position_not_negative"),
        CheckConstraint("price >= 0 AND price <= 99999999.99", name="price_range"),
        CheckConstraint(f"unit IN ({_in_list(ExtraUnit)})", name="unit_known"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    package_id: Mapped[int] = mapped_column(
        ForeignKey("event_packages.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(300), default="", server_default="")
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    unit: Mapped[str] = mapped_column(String(20))


class PackageGalleryImage(Base):
    __tablename__ = "package_gallery_images"
    __table_args__ = (
        UniqueConstraint("package_id", "position"),
        CheckConstraint("position >= 0", name="position_not_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    package_id: Mapped[int] = mapped_column(
        ForeignKey("event_packages.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]
    url: Mapped[str] = mapped_column(String(500))
