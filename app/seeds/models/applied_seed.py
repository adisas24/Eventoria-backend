from __future__ import annotations

from datetime import datetime

from sqlalchemy import TIMESTAMP, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class AppliedSeed(Base):
    """Dev seed ledger: which seed items were applied once (like alembic_version for migrations).

    No foreign key on purpose: deleting a seeded package keeps its ledger row, so the seed never
    brings a removed package back, and renaming one never makes the seed create a duplicate.
    """

    __tablename__ = "applied_seeds"

    id: Mapped[int] = mapped_column(primary_key=True)
    seed_key: Mapped[str] = mapped_column(String(100), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )
