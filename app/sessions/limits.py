"""How many questions one person may ask, so that nobody uses up everyone's free requests.

Kept in memory only, and forgotten at midnight. "Delete my data" leaves the count, or it would be a
way around the limit.
"""

import time
from collections import defaultdict
from datetime import date, datetime
from typing import Literal

from app.config import settings
from app.transit.otp import IST


class Limits:
    def __init__(self):
        self._day: date | None = None
        self._today: dict[int, int] = defaultdict(int)
        self._latest: dict[int, list[float]] = {}  # the last minute

    def tidy(self) -> None:
        now, day = time.monotonic(), datetime.now(IST).date()
        if day != self._day:
            self._day = day
            self._today.clear()
        latest = {who: [t for t in times if now - t < 60] for who, times in self._latest.items()}
        self._latest = {who: times for who, times in latest.items() if times}

    def reached(self, who: int) -> Literal["slow_down", "enough_today"] | None:
        """Count one more question, or say which limit stops it. Refused ones don't count."""
        self.tidy()
        if self._today[who] >= settings.questions_a_day:
            return "enough_today"
        if len(self._latest.get(who, [])) >= settings.questions_a_minute:
            return "slow_down"
        self._today[who] += 1
        self._latest.setdefault(who, []).append(time.monotonic())
        return None


limits = Limits()
