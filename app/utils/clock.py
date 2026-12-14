from __future__ import annotations

from datetime import date, datetime
from typing import Protocol
from zoneinfo import ZoneInfo

from app.utils.di import inject

# Calendar dates are days in Montenegro, not instants (ADR-020).
PODGORICA = ZoneInfo("Europe/Podgorica")


class IClock(Protocol):
    def today(self) -> date: ...


@inject(alias=IClock)
class PodgoricaClock(IClock):
    """Today's date for every date rule; injected, so tests can freeze it around midnight (ADR-020)."""

    def today(self) -> date:
        return datetime.now(PODGORICA).date()
