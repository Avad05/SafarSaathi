"""Next buses, from the timetable in data/buses.sqlite and the live feed.

The timetable is fair about when a bus is at a stop, but has buses travelling twice as fast as they
do. So travel times come from the live feed, or from the distance at the speed we measured.
"""

import asyncio
import logging
import sqlite3
import time
from array import array
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2

from app.stops.bus_names import BusNames, side
from app.stops.landmarks import Spot, km
from app.stops.resolver import Stations
from app.transit.otp import IST

log = logging.getLogger(__name__)

DATABASE = Path("data/buses.sqlite")
LIVE_URL = "https://maps.reclaim.city/mumbai/rt/trip_updates.pb"
POSITIONS_URL = "https://maps.reclaim.city/mumbai/rt/vehicle_positions.pb"
KEEP_SECONDS = 30
STALE_SECONDS = 120  # older live data must not be called live
WALK = 3.5  # walking a km costs as much as riding this many
WALKABLE_KM = 0.8  # in a straight line
WALK_MINUTES = 13  # per km in a straight line
SPEED_KMH = 15  # straight line between stops: median of 714 live buses, Thursday 3 pm
LATE = timedelta(minutes=45)  # how far a live bus may be from its timetable
AHEAD = timedelta(hours=3)
LOST = timedelta(minutes=10)  # a bus not heard from for longer than this could be anywhere
BEHIND = 15  # stops. The feed's "next stop" is worked out, often 3 stops past the last position


@dataclass(frozen=True)
class BusStops:
    stops: dict[str, float]  # stop ID -> km from the station, 0 if found by its own name
    station: str | None = None  # the train or metro station they are near


@dataclass(frozen=True)
class Bus:
    route: str
    towards: str
    origin: str  # stop names, in English only
    destination: str | None
    departs: datetime
    arrives: datetime | None
    live: bool
    walk_before: int = 0  # minutes from the station to the bus stop, and back at the other end
    walk_after: int = 0
    stop: str = ""  # stop ID and trip ID, to look for it in the live feed later
    trip: str = ""


@dataclass(frozen=True)
class Sighting:
    """Where a bus was when it last sent its position. That is often a few minutes ago."""

    route: str
    towards: str
    trip: str
    lat: float
    lon: float
    heading: int  # degrees, 0 is north
    seen: datetime
    near: str  # the stop on its route it was nearest to
    stop: str = ""  # the name of the stop they are waiting at
    stop_id: str = ""
    left: int | None = None  # how many stops it was away from there
    arrives: datetime | None = None  # there, as the feed predicts


class NoBusData(Exception):
    """The timetable is missing or has expired."""


class Buses:
    def __init__(
        self, database: Path = DATABASE, transport: httpx.AsyncBaseTransport | None = None
    ):
        self._path = database
        self._transport = transport
        self._db: sqlite3.Connection | None = None
        self._live: dict[str, dict[str, int]] = {}
        self._fetched = float("-inf")
        self._lock = asyncio.Lock()
        self._seen: dict[str, gtfs_realtime_pb2.VehiclePosition] = {}
        self._looked = float("-inf")
        self._looking = asyncio.Lock()

    def _open(self) -> sqlite3.Connection:
        if not self._db:
            if not self._path.exists():
                raise NoBusData("Run: uv run python -m pipeline.build_buses")
            # A copy in memory, or Windows would not let an update replace the file
            file = sqlite3.connect(f"{self._path.resolve().as_uri()}?mode=ro", uri=True)
            self._db = sqlite3.connect(":memory:")
            file.backup(self._db)
            file.close()
            self._stops = dict(self._db.execute("SELECT id, name FROM stops"))
            try:
                rows = self._db.execute("SELECT id, lat, lon FROM stops")
                self._at = {stop: (lat, lon) for stop, lat, lon in rows}
            except sqlite3.OperationalError:
                self._at = {}
                log.warning("Bus stops near a place: run uv run python -m pipeline.build_buses")
            self._names = BusNames(list(self._stops.items()))
            [last] = self._db.execute("SELECT valid_until FROM meta").fetchone()
            self._routes = defaultdict(list)  # pattern -> its stops in order, with km so far
            for pattern, stop, travelled in self._db.execute(
                "SELECT pattern, stop, km FROM calls ORDER BY pattern, seq"
            ):
                self._routes[pattern].append((stop, travelled))
            self._pattern = dict(self._db.execute("SELECT id, pattern FROM trips"))
            self._stations = defaultdict(list)  # stop -> the stations near it
            self._around: dict[str, dict[str, float]] = {}  # station -> the stops near it
            for station, stop, away in self._db.execute("SELECT station, stop, km FROM near"):
                self._stations[stop].append((station, away))
                self._around.setdefault(station, {})[stop] = away
            self._last_day = datetime.strptime(last, "%Y%m%d").date()
        return self._db

    def reload(self) -> None:
        """Read the file again the next time it is needed."""
        self._db = None

    def find(self, name: str, stations: Stations) -> BusStops | None:
        """Bus stops near the station with this name, or else with this name themselves."""
        db = self._open()
        if place := stations.find(name):
            marks = ",".join("?" * len(place.stops))
            query = f"SELECT stop, min(km) FROM near WHERE station IN ({marks}) GROUP BY stop"
            stops = dict(db.execute(query, place.stops))
            wanted = side(name)
            kept = {
                s: away
                for s, away in stops.items()
                if not wanted or side(self._stops[s]) in (None, wanted)
            }
            if kept:
                return BusStops(kept, place.stops[0])
        stops = self._names.find(name)
        return BusStops(dict.fromkeys(stops, 0.0)) if stops else None

    def near(self, spot: Spot, within: float = WALKABLE_KM) -> dict[str, float]:
        """Stop ID -> km in a straight line, for the stops near a place, nearest first."""
        self._open()
        away = {stop: km((spot.lat, spot.lon), at) for stop, at in self._at.items()}
        return dict(sorted(((s, d) for s, d in away.items() if d <= within), key=lambda x: x[1]))

    def place(self, stop: str) -> tuple[str, float, float] | None:
        """The name of a stop, and where it is."""
        self._open()
        return (self._stops[stop], *self._at[stop]) if stop in self._at else None

    def name_at(self, lat: float, lon: float) -> str | None:
        """The stop that is exactly here."""
        self._open()
        same = (s for s, at in self._at.items() if km((lat, lon), at) < 0.003)
        return next((self._stops[stop] for stop in same), None)

    def where(self, place: BusStops) -> list[tuple[float, float]]:
        self._open()
        return [self._at[stop] for stop in place.stops if stop in self._at]

    def links(self, place: BusStops, back: bool = False) -> dict[str, tuple[float, BusStops]]:
        """Stations with a direct bus from this place: the minutes it takes with the walks, and
        the bus stops there. With `back`, stations with a direct bus to this place."""
        self._open()
        best: dict[str, float] = {}
        for calls in self._routes.values():
            walk = travelled = None
            for stop, along in reversed(calls) if back else calls:
                if stop in place.stops:
                    away = place.stops[stop] * WALK_MINUTES
                    # Board here if it beats having boarded earlier
                    rode = abs(along - travelled) / SPEED_KMH * 60 if walk is not None else 0
                    if walk is None or away < walk + rode:
                        walk, travelled = away, along
                if walk is None:
                    continue
                for station, away in self._stations.get(stop, ()):
                    ride = abs(along - travelled) / SPEED_KMH * 60
                    if ride:
                        minutes = walk + ride + away * WALK_MINUTES
                        best[station] = min(minutes, best.get(station, minutes))
        return {
            station: (minutes, BusStops(self._around[station], station))
            for station, minutes in best.items()
        }

    def by_name(self, stops: dict[str, float]) -> dict[str, BusStops]:
        """The two sides of a road are two stops with one name."""
        names: dict[str, dict[str, float]] = {}
        for stop, away in stops.items():
            names.setdefault(self._stops[stop], {})[stop] = away
        return {name: BusStops(same) for name, same in names.items()}

    async def next(
        self,
        origin: BusStops,
        destination: BusStops | None,
        route: str | None,
        start: datetime,
        now: datetime,
        until: datetime | None = None,
    ) -> list[Bus]:
        """Direct buses from `start` on, soonest first. With `until`, those arriving by then."""
        db = self._open()
        if start.date() > self._last_day:
            raise NoBusData(f"The bus timetable ended on {self._last_day}")
        live = await self._updates()
        found: dict[str, Bus] = {}
        for pattern, (a, b) in self._patterns(db, origin, destination).items():
            number, towards = db.execute(
                "SELECT route, towards FROM patterns WHERE id = ?", (pattern,)
            ).fetchone()
            if route and not _same_route(route, number):
                continue
            ride = timedelta(hours=(b[2] - a[2]) / SPEED_KMH) if b else None
            for trip, blob in db.execute(
                "SELECT id, times FROM trips WHERE pattern = ?", (pattern,)
            ):
                at = array("i", blob)[a[1]]
                for day in (-1, 0, 1):
                    midnight = start.replace(hour=0, minute=0, second=0, microsecond=0)
                    departs = midnight + timedelta(days=day, seconds=at)
                    if not start - LATE <= departs <= start + AHEAD:
                        continue
                    update = live.get(trip) if abs(departs - now) <= AHEAD else None
                    if update is not None:
                        if a[0] not in update:
                            continue  # it has passed this stop
                        departs = datetime.fromtimestamp(update[a[0]], IST)
                    arrives = departs + ride if b else None
                    if b and update and update.get(b[0], 0) > update[a[0]]:
                        arrives = datetime.fromtimestamp(update[b[0]], IST)
                    if departs < start or (until and arrives and arrives > until):
                        continue
                    bus = Bus(
                        number,
                        towards,
                        self._stops[a[0]],
                        self._stops[b[0]] if b else None,
                        departs,
                        arrives,
                        update is not None,
                        round(origin.stops[a[0]] * WALK_MINUTES),
                        round(destination.stops[b[0]] * WALK_MINUTES) if b else 0,
                        a[0],
                        trip,
                    )
                    # A trip can appear once for each way of matching its stops
                    if trip not in found or bus.departs < found[trip].departs:
                        found[trip] = bus
        # The feed lists some trips twice, a minute or less apart
        unique = {}
        for bus in sorted(found.values(), key=lambda x: (not x.live, x.departs)):
            key = (bus.route, bus.towards, bus.origin, bus.departs.replace(second=0))
            unique.setdefault(key, bus)
        return sorted(unique.values(), key=lambda x: x.departs)

    async def live(self, trip: str, stop: str) -> tuple[bool, datetime | None]:
        """Whether the feed has this bus, and when it leaves this stop, if it is still to come."""
        update = (await self._updates()).get(trip)
        time = update.get(stop) if update else None
        return update is not None, datetime.fromtimestamp(time, IST) if time else None

    async def track(self, trip: str, stop: str, now: datetime) -> Sighting | None:
        """Where this bus is, for someone waiting at this stop. Nothing if we have lost it, or if
        it has passed them."""
        self._open()
        positions, updates = await asyncio.gather(self._positions(), self._updates())
        time = updates.get(trip, {}).get(stop)
        if trip not in positions or not time:
            return None
        return self._sighting(positions[trip], now, stop, datetime.fromtimestamp(time, IST))

    async def running(self, route: str, now: datetime) -> list[Sighting]:
        """Every bus of this route that is sending its position, last seen first."""
        self._open()
        found = {}
        for trip, position in (await self._positions()).items():
            asked = trip in self._pattern and _same_route(route, self._number(trip)[0])
            if asked and (seen := self._sighting(position, now)):
                # The feed lists some buses twice, under two trips
                found.setdefault(position.vehicle.id or trip, seen)
        return sorted(found.values(), key=lambda s: s.seen, reverse=True)

    def _number(self, trip: str) -> tuple[str, str]:
        return self._db.execute(
            "SELECT route, towards FROM patterns WHERE id = ?", (self._pattern[trip],)
        ).fetchone()

    def _sighting(
        self, bus, now: datetime, stop: str = "", arrives: datetime | None = None
    ) -> Sighting | None:
        trip, at = bus.trip.trip_id, (bus.position.latitude, bus.position.longitude)
        seen = datetime.fromtimestamp(bus.timestamp, IST)
        if trip not in self._pattern or now - seen > LOST:
            return None
        calls = [call for call, _ in self._routes[self._pattern[trip]]]
        # A route can pass one place twice, so look only at the stops just before its next one
        upcoming = [i for i, call in enumerate(calls) if call == bus.stop_id]
        last = min(upcoming, key=lambda i: abs(i - bus.current_stop_sequence), default=None)
        first = 0 if last is None else max(0, last - BEHIND)
        around = range(first, len(calls) if last is None else last + 1)
        around = [i for i in around if calls[i] in self._at]
        if not around:
            return None
        here = min(around, key=lambda i: (km(at, self._at[calls[i]]), -i))
        theirs = [i for i, call in enumerate(calls) if call == stop and i >= here]
        if stop and not theirs:
            return None
        return Sighting(
            *self._number(trip),
            trip,
            *at,
            round(bus.position.bearing) % 360,
            seen,
            self._stops[calls[here]],
            self._stops.get(stop, ""),
            stop,
            theirs[0] - here if theirs else None,
            arrives,
        )

    def _patterns(self, db, origin: BusStops, destination: BusStops | None) -> dict:
        """Pattern -> (stop, position, km) to board and to get off, for the least riding
        and walking."""

        def calls(place: BusStops) -> dict[int, list[tuple]]:
            marks = ",".join("?" * len(place.stops))
            query = f"SELECT pattern, stop, seq, km FROM calls WHERE stop IN ({marks})"
            found = defaultdict(list)
            for pattern, *call in db.execute(query, tuple(place.stops)):
                found[pattern].append(tuple(call))
            return found

        board = calls(origin)
        if not destination:
            lasts = {}
            for pattern in board:
                [lasts[pattern]] = db.execute(
                    "SELECT max(seq) FROM calls WHERE pattern = ?", (pattern,)
                ).fetchone()
            firsts = {p: min(c, key=lambda x: origin.stops[x[0]]) for p, c in board.items()}
            return {p: (a, None) for p, a in firsts.items() if a[1] < lasts[p]}

        def cost(pair: tuple[tuple, tuple]) -> float:
            a, b = pair
            return b[2] - a[2] + WALK * (origin.stops[a[0]] + destination.stops[b[0]])

        leave = calls(destination)
        found = {}
        for pattern in board.keys() & leave.keys():
            pairs = [(a, b) for a in board[pattern] for b in leave[pattern] if a[1] < b[1]]
            if pairs:
                found[pattern] = min(pairs, key=cost)
        return found

    async def _updates(self) -> dict[str, dict[str, int]]:
        """Trip -> stop -> predicted time. Empty if the feed is down or old."""
        async with self._lock:
            if time.monotonic() - self._fetched < KEEP_SECONDS:
                return self._live
            self._live, self._fetched = {}, time.monotonic()
            for entity in await self._fetch(LIVE_URL):
                update = entity.trip_update
                self._live[update.trip.trip_id] = {
                    s.stop_id: s.departure.time or s.arrival.time for s in update.stop_time_update
                }
            return self._live

    async def _positions(self) -> dict[str, gtfs_realtime_pb2.VehiclePosition]:
        """Trip -> its bus. Kept for half a minute only: positions belong to the operators, so
        we may not store them."""
        async with self._looking:
            if time.monotonic() - self._looked >= KEEP_SECONDS:
                self._seen, self._looked = {}, time.monotonic()
                found = [entity.vehicle for entity in await self._fetch(POSITIONS_URL)]
                self._seen = {bus.trip.trip_id: bus for bus in found if bus.trip.trip_id}
            return self._seen

    async def _fetch(self, url: str) -> list:
        """What is in a live feed. Nothing if it is down or old."""
        try:
            async with httpx.AsyncClient(timeout=6, transport=self._transport) as client:
                response = await client.get(url)
            feed = gtfs_realtime_pb2.FeedMessage()
            feed.ParseFromString(response.raise_for_status().content)
        except (httpx.HTTPError, DecodeError) as error:
            log.warning("Live buses failed: %s", type(error).__name__)
            return []
        if time.time() - feed.header.timestamp > STALE_SECONDS:
            log.warning("Live buses are out of date")
            return []
        return list(feed.entity)


def _same_route(asked: str, number: str) -> bool:
    """ "332" also means "332 AS" and "332 LTD"; "A-332" is said for the air-conditioned one."""
    digits = "".join(str(int(c)) for c in asked if c.isdecimal())  # also "३३२"
    return bool(digits) and digits == "".join(c for c in number.split()[0] if c.isdigit())


buses = Buses()
