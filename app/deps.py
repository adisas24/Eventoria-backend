from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.auth.exceptions.auth import InvalidTokenException, NotAuthenticatedException
from app.auth.schemas.auth import CurrentUser
from app.auth.services.auth import IAuthService
from app.utils.di import get_di_entity

__all__ = ["get_current_user", "get_di_entity", "get_optional_user"]

# auto_error=False: a missing header is handled below, as a 401 with our error shape (not a 403).
# It stays a dependency so the OpenAPI docs keep their "Authorize" button for Bearer tokens.
security = HTTPBearer(auto_error=False)


def get_optional_user(
    request: Request,
    auth_service: Annotated[IAuthService, Depends(get_di_entity(IAuthService))],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
) -> CurrentUser | None:
    """The signed-in user, or None when there is no Authorization header. For endpoints that work both ways.

    HTTPBearer answers None both for a missing header and for a malformed one (`Token x`, `Basic ...`,
    `Bearer` without a token, an empty header). Only a missing header is a guest: anything else that was
    sent is a broken credential, `401 invalid_token`, never a silent guest (docs/entities.md, Auth).
    """
    if request.headers.get("Authorization") is None:
        return None
    if credentials is None:
        raise InvalidTokenException
    return auth_service.get_current_user(token=credentials.credentials)


def get_current_user(
    current_user: Annotated[CurrentUser | None, Depends(get_optional_user)],
) -> CurrentUser:
    """The signed-in user; 401 without a valid token. Every write endpoint depends on this (ADR-006)."""
    if current_user is None:
        raise NotAuthenticatedException
    return current_user
