from __future__ import annotations

from fastapi import APIRouter

from app.tasks.api.attachment import router as attachment_router
from app.tasks.api.planning import router as planning_router
from app.tasks.api.task import router as task_router

router = APIRouter(tags=["Planning"])

router.include_router(planning_router)
router.include_router(task_router)
router.include_router(attachment_router)
