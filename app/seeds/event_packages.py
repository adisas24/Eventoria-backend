"""Seed the 9 packages of the frontend mock (frontend commit 2707a4d), verbatim, through the ledger."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from app.auth.schemas.auth import CurrentUser
from app.auth.services.auth import IAuthService
from app.database.session_handler import db_session_handler
from app.packages.exceptions.event_package import PackageTitleTakenException
from app.packages.schemas.event_package import EventPackageCreateRequestSchema
from app.packages.services.event_package import IEventPackageService
from app.seeds.repositories.applied_seed import IAppliedSeedRepository
from app.users.models.user import UserRole
from app.utils.di import get_from_di_container

logger = logging.getLogger(__name__)

# Oldest first (by the mock's createdAt), so the newest-first catalogue shows them in the mock's order.
PACKAGES_FILE = Path(__file__).parent / "data" / "event_packages.json"
SEED_ONLY_FIELDS = ("seedKey", "mockCreatedAt")


def load_seed_packages() -> list[dict[str, Any]]:
    packages: list[dict[str, Any]] = json.loads(PACKAGES_FILE.read_text(encoding="utf-8"))
    return packages


def seed_event_packages(organizer_email: str) -> None:
    """Create each package that the ledger has not seen yet, one transaction per package."""
    organizer = _find_organizer(organizer_email)
    if organizer is None:
        logger.warning("No ORGANIZER %s; the seed packages need an owner, skipped", organizer_email)
        return
    for item in load_seed_packages():
        seed_key = item["seedKey"]
        try:
            created = _seed_package(item, organizer)
        except PackageTitleTakenException:
            # An organizer already made a package with this title: keep theirs, write no ledger row,
            # so a later run can still add it once the title is free.
            logger.warning("Seed package %s skipped: title %r is taken", seed_key, item["title"])
            continue
        if created:
            logger.info("Created seed package %s", seed_key)


@db_session_handler
def _find_organizer(email: str) -> CurrentUser | None:
    user = get_from_di_container(IAuthService).get_user_by_email(email)
    return user if user is not None and user.role == UserRole.ORGANIZER else None


@db_session_handler
def _seed_package(item: dict[str, Any], organizer: CurrentUser) -> bool:
    """Package, its child rows and its ledger row commit together, or not at all."""
    ledger = get_from_di_container(IAppliedSeedRepository)
    seed_key = item["seedKey"]
    # The ledger decides, not the title: a renamed package is not re-created, a removed one not restored.
    if ledger.is_applied(seed_key):
        return False
    # The same schema as the API, so every seed package is validated like a request body.
    data = EventPackageCreateRequestSchema.model_validate(
        {key: value for key, value in item.items() if key not in SEED_ONLY_FIELDS}
    )
    get_from_di_container(IEventPackageService).create(data=data, current_user=organizer)
    ledger.add(seed_key)
    return True
