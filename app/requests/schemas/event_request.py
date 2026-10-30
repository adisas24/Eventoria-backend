from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    EmailStr,
    Field,
    PlainSerializer,
    StringConstraints,
    ValidationInfo,
    field_validator,
)

from app.packages.models.event_package import EventType
from app.requests.models.event_request import BUDGET_MAX, PlanningColor, RequestStatus
from app.utils.schemas import CamelCaseModel, CamelCaseResponseModel, UtcDatetime

# The same rules as the frontend form (event-request-schema.ts) and docs/entities.md "EventRequest".
ContactName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
ContactPhone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[+\d\s-]{6,20}$")]
Location = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
Message = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
# A 24-hour wall time in Europe/Podgorica, 00:00-23:59.
MeetingTime = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
# A Money amount with the form's upper bound; a JSON number on the way out.
Budget = Annotated[
    Decimal,
    Field(ge=0, le=BUDGET_MAX, max_digits=10, decimal_places=2),
    PlainSerializer(float, return_type=float, when_used="json"),
]
PackageId = Annotated[int, Field(ge=1, le=2_147_483_647)]


class MeetingNotBeforeEventError(ValueError):
    def __init__(self) -> None:
        super().__init__("Please choose a meeting date before the event date")


class EventRequestCreateRequestSchema(CamelCaseModel):
    """`id`, `clientId`, `status` and the dates are server-set: a body value is ignored."""

    package_id: PackageId | None = None
    event_type: EventType
    event_date: date
    preferred_meeting_date: date
    preferred_meeting_time: MeetingTime
    guest_count: Annotated[int, Field(ge=1, le=2000)]
    location: Location
    budget: Budget | None = None
    contact_name: ContactName
    contact_email: EmailStr
    contact_phone: ContactPhone
    message: Message = ""
    # Consent to store and use the details to answer the request; anything but true is 422.
    privacy_consent: Literal[True]

    @field_validator("preferred_meeting_date")
    @classmethod
    def _meeting_before_event(cls, value: date, info: ValidationInfo) -> date:
        # event_date is declared first, so it is in info.data (unless it failed its own check). A field
        # validator keeps the key preferredMeetingDate; a model validator would be keyed "body".
        event_date = info.data.get("event_date")
        if event_date is not None and value >= event_date:
            raise MeetingNotBeforeEventError
        return value


class RequestStatusUpdateSchema(CamelCaseModel):
    status: RequestStatus
    organizer_note: Note | None = None


class RequestColorUpdateSchema(CamelCaseModel):
    # Required key; null clears the colour.
    color: PlanningColor | None


class RequestPackageSummarySchema(CamelCaseResponseModel):
    id: int
    title: str
    event_type: EventType
    cover_image_url: str | None


class RequestClientSummarySchema(CamelCaseResponseModel):
    id: int
    display_name: str
    email: str


class NotificationSchema(CamelCaseResponseModel):
    # No email delivery in the MVP: the backend reports it honestly instead of claiming "sent".
    email: Literal["NOT_CONFIGURED"] = "NOT_CONFIGURED"


class EventRequestResponseSchema(CamelCaseResponseModel):
    """What the sender (guest or client) sees: no organizer-only fields (ADR-021)."""

    id: int
    client_id: int | None
    package_id: int | None
    event_type: EventType
    event_date: date
    preferred_meeting_date: date
    # None for requests sent before the time was asked for.
    preferred_meeting_time: str | None
    guest_count: int
    location: str
    budget: Budget | None
    contact_name: str
    contact_email: str
    contact_phone: str
    message: str
    privacy_consent: bool
    status: RequestStatus
    organizer_note: str | None
    status_changed_at: UtcDatetime
    created_at: UtcDatetime
    updated_at: UtcDatetime
    package: RequestPackageSummarySchema | None
    notification: NotificationSchema | None


class EventRequestOrganizerResponseSchema(EventRequestResponseSchema):
    """The organizer view adds the account, the contact link (not built yet: always null), the planning
    colour and the read state.

    These fields must stay required (no default): the endpoints return the union of both views, and a
    sender response would otherwise also match this schema and leak them."""

    client: RequestClientSummarySchema | None
    client_contact_id: int | None
    planning_color: PlanningColor | None
    seen_by_organizer_at: UtcDatetime | None
