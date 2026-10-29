from __future__ import annotations

from fastapi import APIRouter

from app.packages.api.event_package import router as event_package_router

router = APIRouter(tags=["Packages"])

router.include_router(event_package_router)
