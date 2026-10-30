from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import Depends, Query

from app.auth.schemas.auth import CurrentUser
from app.database.session_handler import DBAPIRouter
from app.deps import get_current_user, get_di_entity
from app.tasks.schemas.task import PlanningOptionsSchema, PlanningWeekSchema
from app.tasks.services.planning import IPlanningService

router = DBAPIRouter(prefix="/planning")

PlanningService = Annotated[IPlanningService, Depends(get_di_entity(IPlanningService))]


@router.get(
    path="",
    summary="Planning board: tasks and event markers (organizer or staff)",
    description="Inclusive calendar dates, at most 42 days. Staff get only their own tasks and the "
    "D-DAYs of those events.",
)
def get_planning(
    start: Annotated[date, Query(alias="from")],
    end: Annotated[date, Query(alias="to")],
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    planning_service: PlanningService,
) -> PlanningWeekSchema:
    return planning_service.week(start=start, end=end, current_user=current_user)


@router.get(path="/options", summary="Requests and staff for the task form (organizer only)")
def get_planning_options(
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    planning_service: PlanningService,
) -> PlanningOptionsSchema:
    return planning_service.options(current_user=current_user)
