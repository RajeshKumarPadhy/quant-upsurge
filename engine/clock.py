"""Wall clock in IST. Swappable so the engine can be driven by a simulated clock in tests."""
from __future__ import annotations

import time as _time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


class Clock:
    def now(self) -> datetime:
        """Current time as a naive datetime in IST."""
        return datetime.now(IST).replace(tzinfo=None)

    def sleep(self, seconds: float) -> None:
        _time.sleep(seconds)


class SimClock(Clock):
    def __init__(self, start: datetime):
        self._now = start

    def now(self) -> datetime:
        return self._now

    def sleep(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)
