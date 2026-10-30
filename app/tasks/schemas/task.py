from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import Field, PlainSerializer, StringConstraints, field_validator

from app.packages.models.event_package import EventType
from app.requests.models.event_request import PlanningColor, RequestStatus
from app.tasks.models.task import TaskStatus
from app.utils.schemas import CamelCaseModel, CamelCaseResponseModel, UtcDatetime

# The same rules as the frontend mock (lib/mock-server/tasks.ts) and docs/entities.md "Task".
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
LongText = Annotated[str, Field(max_length=2000)]
StartTime = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Hours = Annotated[
    Decimal,
    Field(ge=Decimal("0.5"), le=24, multiple_of=Decimal("0.5")),
    PlainSerializer(float, return_type=float, when_used="json"),
]
Id = Annotated[int, Field(ge=1, le=2_147_483_647)]
ReportBody = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=4000)]


class NullNotAllowedError(ValueError):
    def __init__(self) -> None:
        super().__init__("Must not be null")


class TaskCreateRequestSchema(CamelCaseModel):
    request_id: Id
    title: Title
    description: LongText = ""
    date: dt.date
    start_time: StartTime | None = None
    duration_hours: Hours
    assignee_id: Id
    status: TaskStatus = TaskStatus.TODO
    notes: LongText = ""


_NOT_NULLABLE = (
    "request_id",
    "title",
    "description",
    "date",
    "duration_hours",
    "assignee_id",
    "status",
    "notes",
)


class TaskUpdateRequestSchema(CamelCaseModel):
    """Any subset of the create fields; the frontend sends all of them."""

    request_id: Id | None = None
    title: Title | None = None
    description: LongText | None = None
    date: dt.date | None = None
    start_time: StartTime | None = None  # null clears the time
    duration_hours: Hours | None = None
    assignee_id: Id | None = None
    status: TaskStatus | None = None
    notes: LongText | None = None

    @field_validator(*_NOT_NULLABLE, mode="before")
    @classmethod
    def _no_explicit_null(cls, value: Any) -> Any:
        # Runs only for fields that were sent: an explicit null on a required field is 422 (P6 rule).
        if value is None:
            raise NullNotAllowedError
        return value


class TaskStatusUpdateSchema(CamelCaseModel):
    status: TaskStatus


class TaskReportCreateRequestSchema(CamelCaseModel):
    body: ReportBody


class TaskResponseSchema(CamelCaseResponseModel):
    """One shape for organizers and staff: it carries no client email, phone or budget."""

    id: int
    request_id: int
    title: str
    description: str
    date: dt.date
    start_time: str | None
    duration_hours: Hours
    assignee_id: int
    assignee_name: str
    status: TaskStatus
    notes: str
    # Read from the request at read time, so a colour or date change shows on every task.
    color: PlanningColor | None
    client_contact_id: None  # ClientContact is not built in the MVP
    client_name: str
    event_label: str
    event_date: dt.date
    request_status: RequestStatus
    created_at: UtcDatetime
    updated_at: UtcDatetime


class TaskReportAttachmentResponseSchema(CamelCaseResponseModel):
    """Metadata only: the file is downloaded through the authenticated attachment route."""

    id: int
    original_name: str
    content_type: str
    size_bytes: int
    created_at: UtcDatetime


class TaskReportResponseSchema(CamelCaseResponseModel):
    id: int
    task_id: int
    title: str
    body: str
    author_id: int
    author_name: str
    created_at: UtcDatetime
    attachments: list[TaskReportAttachmentResponseSchema]


class PlanningMarkerSchema(CamelCaseResponseModel):
    key: str
    kind: Literal["D_DAY", "MEETING"]
    request_id: int
    date: dt.date
    title: str
    client_name: str
    color: PlanningColor | None
    tentative: bool


class PlanningWeekSchema(CamelCaseResponseModel):
    tasks: list[TaskResponseSchema]
    markers: list[PlanningMarkerSchema]


class PlanningRequestOptionSchema(CamelCaseResponseModel):
    id: int
    label: str
    client_name: str
    color: PlanningColor | None
    event_date: dt.date


class PlanningEmployeeOptionSchema(CamelCaseResponseModel):
    id: int
    name: str


class PlanningOptionsSchema(CamelCaseResponseModel):
    requests: list[PlanningRequestOptionSchema]
    employees: list[PlanningEmployeeOptionSchema]


EVENT_TYPE_LABELS: dict[str, str] = {
    EventType.WEDDING: "Wedding",
    EventType.BIRTHDAY: "Birthday",
    EventType.ANNIVERSARY: "Anniversary",
    EventType.CORPORATE: "Corporate event",
    EventType.CHRISTENING: "Christening",
    EventType.PRIVATE: "Private celebration",
}
