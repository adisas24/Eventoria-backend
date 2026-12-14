"""New passwords for the dev team accounts: `poetry run python manage.py rotate-dev-passwords [--execute]`.

Development only. Without --execute it only shows what it would change. With --execute it asks for each new
password twice with hidden input, so a password is never printed, logged or written to a file. It changes
nothing but the password hash of the seeded team accounts: no user is created or deleted, and roles and every
other table stay as they are.
"""

from __future__ import annotations

import getpass
import sys
from collections.abc import Callable
from typing import TextIO

from app.auth.password import hash_password
from app.auth.repositories.auth import IAuthRepository
from app.config.settings import DEV_ENVIRONMENT, Settings
from app.database.session_handler import db_session_handler
from app.seed import ORGANIZER_EMAIL, STAFF_EMAIL
from app.users.models.user import UserRole
from app.utils.di import get_from_di_container

# The seeded accounts and the role each must have; anything else at that email is left alone.
TEAM_ACCOUNTS = ((ORGANIZER_EMAIL, UserRole.ORGANIZER), (STAFF_EMAIL, UserRole.STAFF))
MIN_LENGTH = 12
MAX_BYTES = 72  # bcrypt's limit


class RotationNotAllowedError(RuntimeError):
    def __init__(self, environment: str) -> None:
        super().__init__(
            f"Dev passwords can only be rotated in development; refusing ENVIRONMENT={environment!r}"
        )


class PasswordRejectedError(ValueError):
    def __init__(self, email: str, reason: str) -> None:
        super().__init__(f"{email}: {reason}; nothing was changed")


def _check(email: str, password: str, repeated: str) -> None:
    if password != repeated:
        raise PasswordRejectedError(email, "the two entries differ")
    if len(password) < MIN_LENGTH:
        raise PasswordRejectedError(email, f"use at least {MIN_LENGTH} characters")
    if len(password.encode()) > MAX_BYTES:
        raise PasswordRejectedError(email, f"use at most {MAX_BYTES} bytes")


@db_session_handler
def rotate_dev_passwords(
    execute: bool,
    ask: Callable[[str], str] = getpass.getpass,
    out: TextIO = sys.stderr,
) -> list[str]:
    """Returns the emails whose password was (or, without execute, would be) changed.

    Runs in one transaction: a rejected password rolls back every change.
    """
    environment = get_from_di_container(Settings).ENVIRONMENT
    if environment != DEV_ENVIRONMENT:
        raise RotationNotAllowedError(environment)

    repository = get_from_di_container(IAuthRepository)
    targets = []
    for email, role in TEAM_ACCOUNTS:
        user = repository.get_user_by_email(email)
        if user is None:
            out.write(f"{email}: no such account, skipped (run `poetry run seed` to create it)\n")
        elif user.role != role:
            out.write(f"{email}: role is {user.role}, not {role}, skipped\n")
        else:
            targets.append(user)

    if not execute:
        for user in targets:
            out.write(f"{user.email} ({user.role}): would get a new password\n")
        out.write("Dry run: nothing changed. Run again with --execute to set the passwords.\n")
        return [user.email for user in targets]

    for user in targets:
        password = ask(f"New password for {user.email} (hidden): ")
        _check(user.email, password, ask("Repeat it: "))
        user.password_hash = hash_password(password)
    for user in targets:
        out.write(f"{user.email}: password changed\n")
    return [user.email for user in targets]
