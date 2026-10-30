from __future__ import annotations

from fastapi import APIRouter

from app.auth.routes import router as auth_router
from app.listings.routes import router as listings_router
from app.packages.routes import router as packages_router
from app.requests.routes import router as requests_router
from app.tasks.routes import router as tasks_router

api_router = APIRouter(prefix="/api")

api_router.include_router(auth_router)
api_router.include_router(listings_router)
api_router.include_router(packages_router)
api_router.include_router(requests_router)
api_router.include_router(tasks_router)
