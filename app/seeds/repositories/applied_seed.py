from __future__ import annotations

from typing import Protocol

from sqlalchemy import select

from app.database.session_factory import ISessionFactory
from app.seeds.models.applied_seed import AppliedSeed
from app.utils.di import inject


class IAppliedSeedRepository(Protocol):
    def is_applied(self, seed_key: str) -> bool: ...

    def add(self, seed_key: str) -> None: ...


@inject(alias=IAppliedSeedRepository)
class AppliedSeedRepository(IAppliedSeedRepository):
    def __init__(self, session_factory: ISessionFactory) -> None:
        self._session_factory = session_factory

    def is_applied(self, seed_key: str) -> bool:
        db = self._session_factory()
        return db.scalar(select(AppliedSeed.id).where(AppliedSeed.seed_key == seed_key)) is not None

    def add(self, seed_key: str) -> None:
        db = self._session_factory()
        db.add(AppliedSeed(seed_key=seed_key))
        db.flush()  # the UNIQUE on seed_key guards a race; the caller's transaction commits
