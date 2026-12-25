"""Metro lines that run every few minutes instead of at fixed times.

The timetable only says "every 6.5 minutes, 05:55 to 22:30" for most lines. The planner leaves
those out of its departure lists, and in a trip it gives one made-up time after another.
"""

import csv
import io
import math
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cached_property
from pathlib import Path

from app.transit.otp import Departure, Ride

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


@dataclass(frozen=True)
class Pattern:
    line: tuple[str | None, str | None]
    towards: str
    days: tuple[bool, ...]
    first: timedelta  # at this station, since midnight
    last: timedelta
    every: int  # minutes, rounded up


class Metro:
    def __init__(self, raw: Path = Path("data/raw")):
        self._raw = raw

    def reload(self) -> None:
        """Read the newest timetable the next time it is needed."""
        for name in ("_patterns", "routes", "_lines"):
            self.__dict__.pop(name, None)

    @cached_property
    def _patterns(self) -> dict[str, list[Pattern]]:
        """Station -> what runs from it."""
        files = list(self._raw.glob("*/metro/metro.gtfs.zip"))
        if not files:
            return {}
        with zipfile.ZipFile(max(files)) as z:
            if "frequencies.txt" not in z.namelist():
                return {}
            tables = "frequencies", "trips", "routes", "calendar", "stops", "stop_times"
            frequencies, trips, routes, calendar, stops, times = (_rows(z, t) for t in tables)
        trips = {t["trip_id"]: t for t in trips}
        routes = {r["route_id"]: (r["route_short_name"], r["route_long_name"]) for r in routes}
        days = {c["service_id"]: tuple(c[day] == "1" for day in DAYS) for c in calendar}
        station = {s["stop_id"]: s.get("parent_station") or s["stop_id"] for s in stops}
        calls = defaultdict(list)
        for t in times:
            calls[t["trip_id"]].append(
                (int(t["stop_sequence"]), t["stop_id"], _since_midnight(t["departure_time"]))
            )
        found = defaultdict(list)
        for f in frequencies:
            trip, visited = trips[f["trip_id"]], sorted(calls[f["trip_id"]])
            for _, stop, at in visited[:-1]:  # nobody boards at the last one
                after = at - visited[0][2]
                found[f"metro:{station[stop]}"].append(
                    Pattern(
                        routes[trip["route_id"]],
                        trip["trip_headsign"],
                        days[trip["service_id"]],
                        _since_midnight(f["start_time"]) + after,
                        _since_midnight(f["end_time"]) + after,
                        math.ceil(int(f["headway_secs"]) / 60),
                    )
                )
        return found

    @cached_property
    def routes(self) -> dict[str, tuple[str, str]]:
        """Route ID -> the short name of its line, and its operator's ID."""
        files = list(self._raw.glob("*/metro/metro.gtfs.zip"))
        if not files:
            return {}
        with zipfile.ZipFile(max(files)) as z:
            return {
                r["route_id"]: (r["route_short_name"], r.get("agency_id", ""))
                for r in _rows(z, "routes")
            }

    @cached_property
    def _lines(self) -> dict[str, tuple[str, ...]]:
        files = list(self._raw.glob("*/metro/metro.gtfs.zip"))
        if not files:
            return {}
        with zipfile.ZipFile(max(files)) as z:
            route = {t["trip_id"]: t["route_id"] for t in _rows(z, "trips")}
            calls = {
                (t["stop_id"].split(":")[0], route[t["trip_id"]]) for t in _rows(z, "stop_times")
            }
        found = defaultdict(set)
        for stop, line in calls:
            found[f"metro:{stop}"].add(self.routes[line][0])
        return {stop: tuple(sorted(lines)) for stop, lines in found.items()}

    def lines_at(self, stop: str) -> tuple[str, ...]:
        """The short names of the lines at this station."""
        return self._lines.get(stop, ())

    def has_gaps(self, stop: str) -> bool:
        """Whether trains here run every few minutes instead of at fixed times."""
        return stop in self._patterns

    def departures(self, stops: tuple[str, ...], when: datetime) -> list[Departure]:
        """What runs from these stations at this time, or starts within 4 hours, as in otp.py."""
        midnight = when.replace(hour=0, minute=0, second=0, microsecond=0)
        found = {}
        for stop in stops:
            for p in sorted(self._patterns.get(stop, []), key=lambda p: p.first):
                first, last = midnight + p.first, midnight + p.last
                soon = when <= last and first <= when + timedelta(hours=4)
                if p.days[when.weekday()] and soon:
                    # The first one of the day does have a time
                    leaves, every = (first, None) if first > when else (when, p.every)
                    departure = Departure(p.line, p.towards, leaves, None, stop, every)
                    found.setdefault((p.line, p.towards), departure)
        return list(found.values())

    def every(self, ride: Ride) -> int | None:
        """How many minutes apart they run, if this ride has no fixed time."""
        stop = ride.stop.split(":")
        now = [
            d
            for d in self.departures((":".join(stop[:2]),), ride.departs)
            if d.line == ride.line and d.departs == ride.departs
        ]
        return now[0].every if now else None


def _since_midnight(time: str) -> timedelta:
    hours, minutes, seconds = map(int, time.split(":"))
    return timedelta(hours=hours, minutes=minutes, seconds=seconds)


def _rows(z: zipfile.ZipFile, name: str) -> list[dict]:
    return list(csv.DictReader(io.TextIOWrapper(z.open(f"{name}.txt"), "utf-8-sig")))


metro = Metro()
