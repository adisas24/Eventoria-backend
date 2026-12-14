from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated

from humps import camelize
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    StringConstraints,
)

NonBlankStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

MONEY_MAX = Decimal("99999999.99")  # what Numeric(10, 2) can hold

# EUR amounts: exact Decimal arithmetic inside, at most 2 decimals, a JSON number outside (P8).
# Without the serializer Pydantic would send Decimal as a JSON string.
Money = Annotated[
    Decimal,
    Field(ge=0, le=MONEY_MAX, max_digits=10, decimal_places=2),
    PlainSerializer(float, return_type=float, when_used="json"),
]


def _as_utc(value: datetime) -> datetime:
    # SQLite returns naive datetimes, Postgres returns aware ones; the API always answers in UTC.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


UtcDatetime = Annotated[datetime, AfterValidator(_as_utc)]


class CamelCaseModel(BaseModel):
    """Base of every request/response schema: snake_case in Python, camelCase in JSON."""

    model_config = ConfigDict(alias_generator=camelize, populate_by_name=True)


class CamelCaseResponseModel(CamelCaseModel):
    """Response schema that can be built straight from a SQLAlchemy model (`model_validate`)."""

    model_config = ConfigDict(alias_generator=camelize, populate_by_name=True, from_attributes=True)
