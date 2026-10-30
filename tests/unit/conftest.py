from __future__ import annotations

from collections.abc import Generator
from unittest.mock import Mock, create_autospec

import pytest

from app.auth.services.auth import IAuthService
from app.database.session_factory import ISessionFactory
from app.listings.services.listing import IListingService
from app.packages.services.event_package import IEventPackageService
from app.requests.services.event_request import IEventRequestService
from app.tasks.services.planning import IPlanningService
from app.tasks.services.task import ITaskService
from app.utils.di import add_to_di_container, get_from_di_container, remove_from_di_container
from tests.unit.utils import MockSessionFactory
from tests.utils import create_current_user


@pytest.fixture(scope="package", autouse=True)
def session_factory() -> Generator[None]:
    previous_session_factory = get_from_di_container(ISessionFactory)
    add_to_di_container(ISessionFactory, MockSessionFactory())
    yield
    add_to_di_container(ISessionFactory, previous_session_factory)


@pytest.fixture(autouse=True)
def auth_service() -> Generator[Mock]:
    """Every request is authenticated as user 1 by default; a test can change the return value."""
    mock_service = create_autospec(IAuthService, instance=True)
    mock_service.get_current_user.return_value = create_current_user(1)
    add_to_di_container(IAuthService, mock_service)
    yield mock_service
    # removing the override restores the original service because it is a "factory"
    remove_from_di_container(IAuthService)


@pytest.fixture
def listing_service() -> Generator[Mock]:
    mock_service = create_autospec(IListingService, instance=True)
    add_to_di_container(IListingService, mock_service)
    yield mock_service
    remove_from_di_container(IListingService)


@pytest.fixture
def package_service() -> Generator[Mock]:
    mock_service = create_autospec(IEventPackageService, instance=True)
    add_to_di_container(IEventPackageService, mock_service)
    yield mock_service
    remove_from_di_container(IEventPackageService)


@pytest.fixture
def request_service() -> Generator[Mock]:
    mock_service = create_autospec(IEventRequestService, instance=True)
    add_to_di_container(IEventRequestService, mock_service)
    yield mock_service
    remove_from_di_container(IEventRequestService)


@pytest.fixture
def task_service() -> Generator[Mock]:
    mock_service = create_autospec(ITaskService, instance=True)
    add_to_di_container(ITaskService, mock_service)
    yield mock_service
    remove_from_di_container(ITaskService)


@pytest.fixture
def planning_service() -> Generator[Mock]:
    mock_service = create_autospec(IPlanningService, instance=True)
    add_to_di_container(IPlanningService, mock_service)
    yield mock_service
    remove_from_di_container(IPlanningService)
