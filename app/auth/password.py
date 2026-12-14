from __future__ import annotations

import secrets

import bcrypt

# bcrypt hashes at most 72 bytes; longer input raises in bcrypt >= 4, so schemas cap passwords at 72.


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))


# A hash of a random value nobody knows, with the same cost as every real hash. Built at import, not on
# the first unknown-email login, so no request ever pays for making it.
_DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(16))


def verify_dummy_password(plain: str) -> None:
    """Spend the time of one real check when there is no user, so login timing reveals no accounts."""
    verify_password(plain, _DUMMY_PASSWORD_HASH)
