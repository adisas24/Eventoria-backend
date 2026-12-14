"""Package photos uploaded by organizers: stored on disk, served publicly only for published packages."""

from __future__ import annotations

import re
import secrets
from pathlib import Path
from typing import Protocol

from app.auth.exceptions.auth import OrganizerOnlyException
from app.auth.schemas.auth import CurrentUser
from app.config.settings import Settings
from app.packages.exceptions.event_package import (
    PackageImageNotFoundException,
    PackageImageRejectedException,
)
from app.packages.repositories.event_package import IEventPackageRepository
from app.tasks.services.storage import detect_content_type
from app.users.models.user import UserRole
from app.utils.di import inject

MAX_PACKAGE_IMAGE_BYTES = 5 * 1024 * 1024
URL_PREFIX = "/api/package-images/"
_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
_NAME = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp)$")


class IPackageImageService(Protocol):
    def upload(self, data: bytes, current_user: CurrentUser) -> str: ...

    def open(self, name: str, current_user: CurrentUser | None) -> tuple[Path, str, bool]: ...


@inject(alias=IPackageImageService)
class PackageImageService(IPackageImageService):
    def __init__(self, settings: Settings, package_repository: IEventPackageRepository) -> None:
        self._root = Path(settings.PACKAGE_IMAGE_DIR).resolve()
        self._package_repository = package_repository

    def upload(self, data: bytes, current_user: CurrentUser) -> str:
        """Stores a JPG, PNG or WebP (decided from its content) and returns its same-origin URL."""
        if current_user.role != UserRole.ORGANIZER:
            raise OrganizerOnlyException
        if not data:
            raise PackageImageRejectedException(PackageImageRejectedException.EMPTY)
        if len(data) > MAX_PACKAGE_IMAGE_BYTES:
            raise PackageImageRejectedException(PackageImageRejectedException.TOO_LARGE)
        content_type = detect_content_type(data)
        if content_type not in _EXTENSIONS:
            raise PackageImageRejectedException(PackageImageRejectedException.WRONG_TYPE)
        name = f"{secrets.token_hex(16)}.{_EXTENSIONS[content_type]}"
        self._root.mkdir(parents=True, exist_ok=True)
        (self._root / name).write_bytes(data)
        return URL_PREFIX + name

    def open(self, name: str, current_user: CurrentUser | None) -> tuple[Path, str, bool]:
        """The file, its type and whether it is public. A photo no published package uses (a draft's,
        or not saved yet) is shown to organizers only; to anyone else it does not exist."""
        if not _NAME.fullmatch(name):
            raise PackageImageNotFoundException
        path = self._root / name
        if not path.is_file():
            raise PackageImageNotFoundException
        public = self._package_repository.is_published_image(URL_PREFIX + name)
        organizer = current_user is not None and current_user.role == UserRole.ORGANIZER
        if not (public or organizer):
            raise PackageImageNotFoundException
        content_type = {v: k for k, v in _EXTENSIONS.items()}[name.rsplit(".", 1)[1]]
        return path, content_type, public
