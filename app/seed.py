"""Demo data for development: `poetry run seed`. Idempotent: running it twice changes nothing."""

from __future__ import annotations

import logging
import secrets
import sys

from app.auth.schemas.auth import RegisterRequestSchema
from app.auth.services.auth import IAuthService
from app.config.settings import DEV_ENVIRONMENT, Settings
from app.database.session_handler import db_session_handler
from app.listings.models.listing import ListingCategory
from app.listings.schemas.listing import ListingCreateRequestSchema
from app.listings.services.listing import IListingService
from app.seeds.event_packages import seed_event_packages
from app.users.models.user import UserRole
from app.utils.di import get_from_di_container
from app.utils.pagination import PaginationParams

logger = logging.getLogger(__name__)

DEMO_EMAIL = "demo@example.com"
# Dev-only team accounts; the seed refuses to run outside ENVIRONMENT=dev.
ORGANIZER_EMAIL = "organizer@example.com"
STAFF_EMAIL = "staff@example.com"
TEAM_ACCOUNTS = [
    (ORGANIZER_EMAIL, "Dev Organizer", UserRole.ORGANIZER),
    (STAFF_EMAIL, "Dev Staff", UserRole.STAFF),
]

DEMO_LISTINGS = [
    ListingCreateRequestSchema(
        title="PlayStation 5 Slim",
        description="Used for six months, two controllers, original box.",
        price=380,
        category=ListingCategory.CONSOLES,
        city="Podgorica",
    ),
    ListingCreateRequestSchema(
        title="Elden Ring (PS5)",
        description="Disc in perfect condition.",
        price=35,
        category=ListingCategory.GAMES,
        city="Nikšić",
    ),
    ListingCreateRequestSchema(
        title="DualSense controller, white",
        description="Barely used.",
        price=45,
        category=ListingCategory.ACCESSORIES,
        city="Budva",
    ),
]


class SeedNotAllowedError(RuntimeError):
    def __init__(self, environment: str) -> None:
        super().__init__(
            f"Demo data is for development only; refusing to seed ENVIRONMENT={environment!r}"
        )


def seed() -> None:
    environment = get_from_di_container(Settings).ENVIRONMENT
    if environment != DEV_ENVIRONMENT:
        raise SeedNotAllowedError(environment)

    new_passwords = _seed()
    for email, password in new_passwords.items():
        # Written only after the commit, so it is never shown for a user that was rolled back, and
        # to stderr rather than through the logger, so no log handler or formatter picks it up.
        # stderr is still captured wherever the process output is collected (a container's logs):
        # the dev-only guard above is what keeps this off shared machines.
        sys.stderr.write(f"Dev account {email} password (shown once): {password}\n")

    # After the accounts are committed: the packages need the dev organizer as their owner.
    seed_event_packages(ORGANIZER_EMAIL)


@db_session_handler
def _seed() -> dict[str, str]:
    """Create the demo data in one transaction; return {email: password} for accounts it created."""
    new_passwords: dict[str, str] = {}
    for email, display_name, role in TEAM_ACCOUNTS:
        _seed_team_account(new_passwords, email, display_name, role)
    _seed_demo_client_and_listings(new_passwords)
    return new_passwords


def _seed_team_account(
    new_passwords: dict[str, str], email: str, display_name: str, role: UserRole
) -> None:
    auth_service = get_from_di_container(IAuthService)
    existing = auth_service.get_user_by_email(email)
    if existing is not None:
        if existing.role != role:
            # Never promote (or change) an account that already exists: its owner chose that email and
            # password, and a team role must never come from whoever registered first.
            logger.warning("%s already exists as %s; not changed to %s", email, existing.role, role)
        else:
            logger.info("Dev %s account already exists: %s", role, email)
        return

    password = secrets.token_urlsafe(12)
    auth_service.provision_account(
        email=email, password=password, display_name=display_name, role=role
    )
    new_passwords[email] = password
    logger.info("Created dev %s account %s", role, email)


def _seed_demo_client_and_listings(new_passwords: dict[str, str]) -> None:
    auth_service = get_from_di_container(IAuthService)
    listing_service = get_from_di_container(IListingService)

    current_user = auth_service.get_user_by_email(DEMO_EMAIL)
    if current_user is None:
        # A random password: no credentials live in the code or in git.
        password = secrets.token_urlsafe(12)
        auth = auth_service.register(
            RegisterRequestSchema(email=DEMO_EMAIL, password=password, display_name="Demo User")
        )
        current_user = auth_service.get_current_user(auth.token)
        new_passwords[DEMO_EMAIL] = password
        logger.info("Created demo user %s", DEMO_EMAIL)
    else:
        logger.info("Demo user already exists: %s", DEMO_EMAIL)

    existing = listing_service.list(search="", pagination_params=PaginationParams(page=1, size=1))
    if existing.total:
        logger.info("Listings already exist (%s), nothing to do", existing.total)
        return

    for data in DEMO_LISTINGS:
        listing_service.create(data=data, current_user=current_user)
    logger.info("Created %s demo listings", len(DEMO_LISTINGS))
