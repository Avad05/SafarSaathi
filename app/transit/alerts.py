"""Closures, delays and changes that the metro's operators announce, from reclaim.city.

The feed is made from the operators' posts, and we can't tell whether it has them all. So having
no notice is never proof that the metro is running normally.
"""

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime

import httpx

from app.replies.markup import plain
from app.stops.resolver import Stations
from app.transit import otp
from app.transit.metro import metro
from app.transit.otp import IST, Departure, Journey, Ride

log = logging.getLogger(__name__)

# The same as service_alerts.pb. The library for that one doesn't know "impactPeriod" yet
URL = "https://metro.reclaim.city/rt/mumbai/service_alerts.json"
KEEP_SECONDS = 60  # they ask for one request every 15 seconds at most
STALE_SECONDS = 1800
LONGEST = 220  # characters of the operator's words
KINDS = {
    "NO_SERVICE": "closed",
    "SIGNIFICANT_DELAYS": "delays",
    "MODIFIED_SERVICE": "changed",
    "REDUCED_SERVICE": "changed",
    "ADDITIONAL_SERVICE": "changed",
    "DETOUR": "changed",
    "NO_EFFECT": "normal",
}
POST = re.compile(r"https://(x|twitter)\.com/\w+/status/\d+")


@dataclass(frozen=True)
class Alert:
    id: str
    kind: str  # one of KINDS, or notice
    lines: tuple[str, ...]  # short names, as in Ride.line
    stops: tuple[str, ...]  # station IDs. Without any, it is about the whole line
    periods: tuple[tuple[datetime, datetime | None], ...]
    words: dict[str, str] = field(hash=False)  # language -> what the operator wrote
    url: str | None = None

    def during(self, when: datetime) -> bool:
        return not self.periods or any(a <= when and (not b or when < b) for a, b in self.periods)

    def over(self, now: datetime) -> bool:
        return bool(self.periods) and all(b and b <= now for _, b in self.periods)

    def starts(self, now: datetime) -> datetime | None:
        """When it begins, if it has not yet."""
        return None if self.during(now) else min(a for a, _ in self.periods if a > now)

    def on_line(self, ride: Ride | Departure) -> bool:
        """Worth telling someone who takes this. It may only be about another part of the line."""
        return (
            self.kind != "normal"
            and ride.stop.startswith("metro:")
            and ride.line[0] in self.lines
            and self.during(ride.departs)
        )

    def shuts(self, ride: Ride | Departure, stations: Stations | None = None) -> bool:
        """Whether they can't take this at all: the line, or a station they use, is closed."""
        if self.kind != "closed" or not self.on_line(ride):
            return False
        if not self.stops or station_id(ride.stop) in self.stops:
            return True
        return isinstance(ride, Ride) and any(
            stations.name(stop, "en") == ride.destination
            for stop in self.stops
            if stop in stations.names
        )


def station_id(stop: str) -> str:
    """ "metro:dadar:l3" is a platform of "metro:dadar"."""
    return ":".join(stop.split(":")[:2])


class Alerts:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self._transport = transport
        self._found: list[Alert] | None = None
        self._fetched = float("-inf")
        self._lock = asyncio.Lock()

    async def now(self, now: datetime) -> list[Alert] | None:
        """Those in force or still to come. None if we can't tell."""
        async with self._lock:
            if time.monotonic() - self._fetched >= KEEP_SECONDS:
                self._found, self._fetched = await self._fetch(), time.monotonic()
        if self._found is None:
            return None
        return [alert for alert in self._found if not alert.over(now)]

    async def _fetch(self) -> list[Alert] | None:
        try:
            async with httpx.AsyncClient(timeout=4, transport=self._transport) as client:
                feed = (await client.get(URL)).raise_for_status().json()
            if time.time() - int(feed["header"]["timestamp"]) > STALE_SECONDS:
                log.warning("Metro alerts are out of date")
                return None
            entities = feed.get("entity", [])
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as error:
            log.warning("Metro alerts failed: %s", type(error).__name__)
            return None
        found = []
        for entity in entities:
            try:
                found.append(_alert(entity))
            except (ValueError, KeyError, TypeError, AttributeError) as error:
                log.warning("Could not read a metro alert: %s", type(error).__name__)
        return found

    async def journeys(
        self,
        origins: tuple[str, ...],
        destinations: tuple[str, ...],
        when: datetime,
        mode: str,
        *args,
        stations: Stations,
        now: datetime,
        **through,
    ) -> tuple[list[Journey], list[Alert]]:
        """The planner's trips, without those that need something closed, and what closed them."""
        found, alerts = await asyncio.gather(
            otp.journeys(origins, destinations, when, mode, *args, **through), self.now(now)
        )
        blocked: dict[Alert, None] = {}
        shut: set[str] = set()
        while alerts:
            lines = set()
            for ride in {ride for journey in found for ride in journey.rides}:
                if why := [alert for alert in alerts if alert.shuts(ride, stations)]:
                    blocked |= dict.fromkeys(why)
                    lines.add(ride.line[0])
            found = [
                j
                for j in found
                if not any(a.shuts(ride, stations) for a in alerts for ride in j.rides)
            ]
            if not lines - shut:
                break
            # Ask for ways round it, by train too if they asked for the metro
            shut |= lines
            without = tuple(
                f"metro:{route}" for route, (line, _) in metro.routes.items() if line in shut
            )
            if not without:
                break
            other = await otp.journeys(
                origins, destinations, when, "any" if mode == "metro" else mode, *args,
                **through, without=without,
            )  # fmt: skip
            known = {journey.rides for journey in found}
            found += [journey for journey in other if journey.rides not in known]
        return found, list(blocked)


def _alert(entity: dict) -> Alert:
    alert = entity["alert"]
    lines, stops = {}, {}
    for part in alert.get("informedEntity", []):
        if stop := part.get("stopId"):
            stops[f"metro:{stop.split(':')[0]}"] = None
        if route := part.get("routeId") or part.get("trip", {}).get("routeId"):
            if route in metro.routes:
                lines[metro.routes[route][0]] = None
        elif stop:
            lines |= dict.fromkeys(metro.lines_at(f"metro:{stop.split(':')[0]}"))
        elif agency := part.get("agencyId"):
            lines |= {line: None for line, whose in metro.routes.values() if whose == agency}
    url = next((t["text"] for t in alert.get("url", {}).get("translation", [])), "")
    # "active" starts when they post it, and "impact" when it happens
    periods = alert.get("impactPeriod") or alert.get("activePeriod") or []
    return Alert(
        entity["id"],
        KINDS.get(alert.get("effect"), "notice"),
        tuple(lines),
        tuple(stops),
        tuple((_time(p.get("start")) or datetime.min.replace(tzinfo=IST), _time(p.get("end"))) for p in periods),
        {
            t.get("language", "en")[:2]: _shorten(t["text"])
            for t in alert.get("headerText", {}).get("translation", [])
        },
        url if POST.fullmatch(url) else None,
    )  # fmt: skip


def _time(seconds: str | None) -> datetime | None:
    return datetime.fromtimestamp(int(seconds), IST) if seconds and int(seconds) else None


def _shorten(text: str) -> str:
    text = " ".join(plain(text).split())
    return text if len(text) <= LONGEST else text[:LONGEST].rsplit(" ", 1)[0] + "…"


_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_NUMBERED = {"1": ("1",), "2": ("2A", "2B"), "2a": ("2A",), "2b": ("2B",), "3": ("3",)}
_NUMBERED |= {"7": ("7",), "9": ("7",)}  # 7 and 9 run as one line
_NAMED = {
    ("aqua", "एक्वा", "ॲक्वा", "अॅक्वा"): ("3",),
    ("blue", "ब्लू"): ("1",),
    ("yellow", "येलो", "यलो"): ("2A", "2B"),
    ("red", "रेड"): ("7",),
    ("mono", "मोनो"): ("M",),
    ("navi mumbai metro", "नवी मुंबई मेट्रो"): ("NM1",),
}
_NUMBER = re.compile(r"(?<!\d)(\d+)\s*(a|b|ए|बी|अ|ब)?(?!\w)")


def lines_in(text: str | None, only_a_number: bool = False) -> tuple[str, ...]:
    """The metro lines someone means by "Metro 3", "aqua line" or "मेट्रो ३"."""
    text = (text or "").translate(_DIGITS).lower()
    a_line = re.search(r"metro|line|मेट्रो|लाइन|लाईन", text)
    for names, lines in _NAMED.items():
        if any(name in text for name in names) and (a_line or only_a_number or "M" in lines):
            return lines
    if (a_line or only_a_number) and (found := _NUMBER.search(text)):
        letter = {"ए": "a", "अ": "a", "बी": "b", "ब": "b"}.get(found[2], found[2] or "")
        return _NUMBERED.get(found[1] + letter, _NUMBERED.get(found[1], ()))
    return ()


alerts = Alerts()
