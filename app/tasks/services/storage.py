"""Private file storage for task report attachments: type detection from content and a local folder."""

from __future__ import annotations

import io
import re
import secrets
import zipfile
from pathlib import Path
from typing import Protocol

from app.config.settings import Settings
from app.utils.di import inject

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_EXTENSIONS = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "application/pdf": "pdf",
    DOCX: "docx",
}
_STORAGE_NAME = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp|pdf|docx)$")


def detect_content_type(data: bytes) -> str | None:
    """The file's real type from its first bytes (never the client's name or MIME type), or None."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"PK\x03\x04") and _is_docx(data):
        return DOCX
    return None


def _is_docx(data: bytes) -> bool:
    # A Word document package; macro-enabled documents (vbaProject.bin) are refused.
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
    except zipfile.BadZipFile:
        return False
    return (
        "[Content_Types].xml" in names
        and "word/document.xml" in names
        and not any(name.lower().endswith("vbaproject.bin") for name in names)
    )


def safe_display_name(filename: str | None) -> str:
    """The uploader's file name for display only: no folders, no control characters, at most 255."""
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch.isprintable()).strip()
    return name[:255] or "attachment"


class StorageNameError(ValueError):
    def __init__(self) -> None:
        super().__init__("Invalid storage name")


class IAttachmentStorage(Protocol):
    def save(self, data: bytes, content_type: str) -> str: ...

    def path(self, storage_name: str) -> Path: ...

    def delete(self, storage_name: str) -> None: ...


@inject(alias=IAttachmentStorage)
class LocalAttachmentStorage(IAttachmentStorage):
    """Files in UPLOAD_DIR under random server names; a path is only ever built from such a name."""

    def __init__(self, settings: Settings) -> None:
        self._root = Path(settings.UPLOAD_DIR).resolve()

    def save(self, data: bytes, content_type: str) -> str:
        storage_name = f"{secrets.token_hex(16)}.{_EXTENSIONS[content_type]}"
        self._root.mkdir(parents=True, exist_ok=True)
        self.path(storage_name).write_bytes(data)
        return storage_name

    def path(self, storage_name: str) -> Path:
        if not _STORAGE_NAME.fullmatch(storage_name):
            raise StorageNameError
        return self._root / storage_name

    def delete(self, storage_name: str) -> None:
        self.path(storage_name).unlink(missing_ok=True)
