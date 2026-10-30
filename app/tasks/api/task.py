from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Path, status

from app.auth.schemas.auth import CurrentUser
from app.database.session_handler import DBAPIRouter
from app.deps import get_current_user, get_di_entity
from app.tasks.schemas.task import (
    TaskCreateRequestSchema,
    TaskReportCreateRequestSchema,
    TaskReportResponseSchema,
    TaskResponseSchema,
    TaskStatusUpdateSchema,
    TaskUpdateRequestSchema,
)
from app.tasks.services.task import ITaskService

router = DBAPIRouter(prefix="/tasks")

TaskId = Annotated[int, Path(ge=1, le=2_147_483_647, alias="taskId")]
TaskService = Annotated[ITaskService, Depends(get_di_entity(ITaskService))]
User = Annotated[CurrentUser, Depends(get_current_user)]


@router.post(path="", status_code=status.HTTP_201_CREATED, summary="Create task (organizer only)")
def create_task(
    data: TaskCreateRequestSchema, current_user: User, task_service: TaskService
) -> TaskResponseSchema:
    return task_service.create(data=data, current_user=current_user)


@router.get(path="/{taskId}", summary="Get task (organizer or the assigned staff member)")
def get_task(task_id: TaskId, current_user: User, task_service: TaskService) -> TaskResponseSchema:
    return task_service.get(task_id=task_id, current_user=current_user)


@router.patch(path="/{taskId}", summary="Edit, reassign or move a task (organizer only)")
def update_task(
    task_id: TaskId, data: TaskUpdateRequestSchema, current_user: User, task_service: TaskService
) -> TaskResponseSchema:
    return task_service.update(task_id=task_id, data=data, current_user=current_user)


@router.delete(
    path="/{taskId}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    summary="Delete a task without reports (organizer only)",
)
def delete_task(task_id: TaskId, current_user: User, task_service: TaskService) -> None:
    task_service.delete(task_id=task_id, current_user=current_user)


@router.patch(
    path="/{taskId}/status", summary="Change task status (organizer or the assigned staff member)"
)
def set_task_status(
    task_id: TaskId, data: TaskStatusUpdateSchema, current_user: User, task_service: TaskService
) -> TaskResponseSchema:
    return task_service.set_status(task_id=task_id, data=data, current_user=current_user)


@router.get(
    path="/{taskId}/reports",
    summary="List task reports (organizer or the assigned staff member)",
    description="Newest first.",
)
def list_task_reports(
    task_id: TaskId, current_user: User, task_service: TaskService
) -> list[TaskReportResponseSchema]:
    return task_service.list_reports(task_id=task_id, current_user=current_user)


@router.post(
    path="/{taskId}/reports",
    status_code=status.HTTP_201_CREATED,
    summary="Write a task report (the assigned staff member only)",
)
def add_task_report(
    task_id: TaskId,
    data: TaskReportCreateRequestSchema,
    current_user: User,
    task_service: TaskService,
) -> TaskReportResponseSchema:
    return task_service.add_report(task_id=task_id, data=data, current_user=current_user)
