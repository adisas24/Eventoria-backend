"""get_optional_user on its own: only a missing Authorization header is a guest (P2)."""

from __future__ import annotations

import asyncio
from unittest.mock import Mock, create_autospec

import pytest
from starlette.requests import Request

from app.auth.exceptions.auth import InvalidTokenException
from app.auth.services.auth import IAuthService
from app.deps import get_optional_user, security
from tests.utils import create_current_user

pytestmark = pytest.mark.unit


def request_with(authorization: str | None) -> Request:
    headers = [] if authorization is None else [(b"authorization", authorization.encode())]
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers})


def call_optional_user(authorization: str | None, auth_service: Mock) -> object:
    request = request_with(authorization)
    # The real HTTPBearer parses the header, exactly as FastAPI runs it before the dependency.
    credentials = asyncio.run(security(request))
    return get_optional_user(request=request, auth_service=auth_service, credentials=credentials)


@pytest.fixture
def mock_auth_service() -> Mock:
    service: Mock = create_autospec(IAuthService, instance=True)
    service.get_current_user.return_value = create_current_user(7)
    return service


def test_missing_header_is_a_guest(mock_auth_service: Mock) -> None:
    assert call_optional_user(None, mock_auth_service) is None
    mock_auth_service.get_current_user.assert_not_called()


@pytest.mark.parametrize("authorization", ["Bearer abc.def.ghi", "bearer abc.def.ghi"])
def test_well_formed_bearer_header_is_checked_by_the_auth_service(
    mock_auth_service: Mock, authorization: str
) -> None:
    user = call_optional_user(authorization, mock_auth_service)

    assert user == create_current_user(7)
    mock_auth_service.get_current_user.assert_called_once_with(token="abc.def.ghi")


@pytest.mark.parametrize(
    "authorization",
    ["Token abc", "Basic dXNlcjpwYXNz", "Bearer", "Bearer ", "", "   ", "abc.def.ghi"],
)
def test_malformed_header_is_invalid_token_not_a_guest(
    mock_auth_service: Mock, authorization: str
) -> None:
    with pytest.raises(InvalidTokenException):
        call_optional_user(authorization, mock_auth_service)

    mock_auth_service.get_current_user.assert_not_called()


def test_invalid_jwt_in_a_bearer_header_is_invalid_token(mock_auth_service: Mock) -> None:
    mock_auth_service.get_current_user.side_effect = InvalidTokenException()

    with pytest.raises(InvalidTokenException):
        call_optional_user("Bearer not-a-jwt", mock_auth_service)

    mock_auth_service.get_current_user.assert_called_once_with(token="not-a-jwt")
