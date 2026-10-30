from __future__ import annotations

from typing import Annotated

from fastapi import Depends, File, Path, UploadFile, status
from fastapi.responses import FileResponse

from app.auth.schemas.auth import CurrentUser
from app.database.session_handler import DBAPIRouter
from app.deps import get_current_user, get_di_entity, get_optional_user
from app.packages.schemas.event_package import PackageImageUploadResponseSchema
from app.packages.services.package_image import MAX_PACKAGE_IMAGE_BYTES, IPackageImageService

router = DBAPIRouter()

ImageService = Annotated[IPackageImageService, Depends(get_di_entity(IPackageImageService))]


@router.post(
    path="/packages/images",
    status_code=status.HTTP_201_CREATED,
    summary="Upload a package photo (organizer only)",
    description="One JPG, PNG or WebP of at most 5 MB. Returns the URL to put in coverImageUrl or "
    "galleryImageUrls; the photo is public once a published package uses it.",
)
def upload_package_image(
    file: Annotated[UploadFile, File()],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    image_service: ImageService,
) -> PackageImageUploadResponseSchema:
    # One byte past the limit is enough to refuse a larger file without reading all of it.
    data = file.file.read(MAX_PACKAGE_IMAGE_BYTES + 1)
    return PackageImageUploadResponseSchema(url=image_service.upload(data, current_user))


@router.get(
    path="/package-images/{name}",
    summary="A package photo (public once a published package uses it; otherwise organizers only)",
    response_class=FileResponse,
)
def get_package_image(
    name: Annotated[str, Path(max_length=64)],
    current_user: Annotated[CurrentUser | None, Depends(get_optional_user)],
    image_service: ImageService,
) -> FileResponse:
    path, content_type, public = image_service.open(name, current_user)
    return FileResponse(
        path,
        media_type=content_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "public, max-age=3600" if public else "private, no-store",
        },
    )
