"""Live delays, platforms and cancellations for local trains, from railradar.in.

This only adds to the timetable. If RailRadar is slow, down, or out of requests, the answer is an
empty board and the bot goes on without it.
"""

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx

from app.config import settings
from app.transit.otp import Departure, Ride

log = logging.getLogger(__name__)

URL = "https://api.railradar.in/v1/stations/{code}/live"
KEEP_SECONDS = 60  # one request serves everyone asking about a station in this time
PAUSE_SECONDS = 600  # after a refusal, such as using up the month's requests
LOOK_BACK = timedelta(minutes=20)  # a train this late may still be worth catching
LOOK_AHEAD = timedelta(minutes=110)  # the board covers two hours

# "scheduled" means RailRadar has nothing live, and "not-started" trains are still at their origin
LIVE_TYPES = {"at-station", "upcoming", "departed"}


@dataclass(frozen=True)
class Status:
    type: str
    scheduled: str  # HH:MM
    delay: int  # minutes, negative if early
    platform: str | None

    @property
    def live(self) -> bool:
        return self.type in LIVE_TYPES

    @property
    def cancelled(self) -> bool:
        return self.type == "cancelled"

    @property
    def gone(self) -> bool:
        return self.type == "departed"


class RailRadar:
    def __init__(self, key: str, transport: httpx.AsyncBaseTransport | None = None):
        self._key = key
        self._transport = transport
        self._boards: dict[str, tuple[float, dict[str, Status]]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._paused_until = 0.0

    async def statuses(
        self, trains: list[Ride] | list[Departure], now: datetime
    ) -> dict[Ride | Departure, Status]:
        """What RailRadar knows about each of these trains, at the station where we board it."""
        soon = [
            t
            for t in trains
            if t.number
            and t.stop.startswith("rail:")
            and now - LOOK_BACK <= t.departs <= now + LOOK_AHEAD
        ]
        codes = sorted({t.stop.removeprefix("rail:") for t in soon})
        boards = dict(zip(codes, await asyncio.gather(*map(self._board, codes)), strict=True))
        found = {}
        for train in soon:
            status = boards[train.stop.removeprefix("rail:")].get(train.number)
            if status and _same_time(status.scheduled, train.departs):
                found[train] = status
        return found

    async def _board(self, code: str) -> dict[str, Status]:
        async with self._locks.setdefault(code, asyncio.Lock()):
            fetched, board = self._boards.get(code, (0.0, {}))
            if fetched and time.monotonic() - fetched < KEEP_SECONDS:
                return board
            if not self._key or time.monotonic() < self._paused_until:
                return {}
            board = await self._fetch(code)
            self._boards[code] = (time.monotonic(), board)
            return board

    async def _fetch(self, code: str) -> dict[str, Status]:
        try:
            async with httpx.AsyncClient(timeout=4, transport=self._transport) as client:
                response = await client.get(
                    URL.format(code=code),
                    params={"hours": 2},
                    headers={"Authorization": f"Bearer {self._key}"},
                )
            if response.status_code in (401, 403, 429):
                self._paused_until = time.monotonic() + PAUSE_SECONDS
            left = response.headers.get("x-ratelimit-remaining-month", "")
            if left.isdigit() and int(left) < 50:
                log.warning("RailRadar: only %s requests left this month", left)
            trains = response.raise_for_status().json()["data"]["trains"]
            return {
                t["train"]["number"]: Status(
                    t["live"]["type"],
                    t["stop"]["departure"],
                    t["live"].get("delayMinutes") or 0,
                    t["stop"].get("platform"),
                )
                for t in trains
                if t.get("live") and t["stop"].get("departure")
            }
        except httpx.HTTPStatusError as error:
            log.warning("RailRadar refused %s: %s", code, error.response.status_code)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as error:
            log.warning("RailRadar failed for %s: %s", code, type(error).__name__)
        return {}


def _same_time(scheduled: str, departs: datetime) -> bool:
    """Guards against a train number that now means a different train."""
    hours, minutes = map(int, scheduled.split(":"))
    gap = abs(hours * 60 + minutes - departs.hour * 60 - departs.minute)
    return min(gap, 1440 - gap) <= 3


railradar = RailRadar(settings.railradar_key)
