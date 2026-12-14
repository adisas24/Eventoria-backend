from __future__ import annotations

from fastapi import APIRouter

from app.requests.api.event_request import router as event_request_router

router = APIRouter(tags=["Requests"])

router.include_router(event_request_router)
