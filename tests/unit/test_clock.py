"""PodgoricaClock: "today" is the date in Europe/Podgorica, not in UTC (ADR-020)."""

from __future__ import annotations

from datetime import UTC, date, datetime, tzinfo

import pytest

from app.utils import clock
from app.utils.clock import PodgoricaClock

pytestmark = pytest.mark.unit


def _frozen_at(instant: datetime) -> type[datetime]:
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> FrozenDatetime:
            moment = instant.astimezone(tz)
            return cls.fromtimestamp(moment.timestamp(), tz)

    return FrozenDatetime


@pytest.mark.parametrize(
    ("utc_instant", "podgorica_today"),
    [
        (datetime(2026, 5, 31, 21, 59, tzinfo=UTC), date(2026, 5, 31)),  # 23:59 summer time (UTC+2)
        (datetime(2026, 5, 31, 22, 30, tzinfo=UTC), date(2026, 6, 1)),  # 00:30, still 31 May in UTC
        (datetime(2026, 12, 31, 23, 30, tzinfo=UTC), date(2027, 1, 1)),  # 00:30 winter time (UTC+1)
    ],
)
def test_today_is_the_date_in_podgorica(
    monkeypatch: pytest.MonkeyPatch, utc_instant: datetime, podgorica_today: date
) -> None:
    monkeypatch.setattr(clock, "datetime", _frozen_at(utc_instant))

    assert PodgoricaClock().today() == podgorica_today
