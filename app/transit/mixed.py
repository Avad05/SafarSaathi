"""Trips that take a bus to the train or metro, from it, or both.

The planner knows trains and metro, and buses.py knows buses. This finds the stations that a
direct bus reaches, asks the planner for the trains between them, and joins the two.
"""

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from app.stops.landmarks import km
from app.stops.resolver import FEEDS, Stations
from app.transit.alerts import alerts
from app.transit.buses import Bus, Buses, BusStops
from app.transit.metro import metro
from app.transit.otp import Journey, Ride
from app.transit.railradar import Status, railradar

TRIED = 5  # stations at an end that needs a bus
TRIED_BOTH = 3  # when both ends do
RAIL_MINUTES = 1.7  # per km in a straight line, only to choose which stations to try
LONGEST_RIDE = 60  # minutes by bus to a station
LONGEST_WALK = 10  # minutes between the station by the bus stop and the one with the train
# Bus times are estimates, so leave more room before a train than between two trains
TO_TRAIN = timedelta(minutes=5)
TO_BUS = timedelta(minutes=3)
PER_CHANGE = timedelta(minutes=5)  # how much sooner a trip must arrive to be worth a change
STEP = timedelta(minutes=15)


@dataclass(frozen=True)
class End:
    """One end of a trip: stations they are at or can walk to, or bus stops to use instead."""

    walks: dict[str, int]  # station -> minutes
    stops: BusStops | None = None


@dataclass(frozen=True)
class Mixed:
    starts: datetime
    ends: datetime
    journey: Journey
    before: Bus | None  # to the first station
    after: Bus | None  # from the last one
    walk_before: int = 0  # to the first station, if there is no bus to it
    walk_after: int = 0
    status: Status | None = None  # of the first train

    @property
    def vehicles(self) -> int:
        return len(self.journey.rides) + bool(self.before) + bool(self.after)


async def find(
    buses: Buses,
    ends: tuple[End, End],
    start: datetime,
    now: datetime,
    mode: str,
    stations: Stations,
    arrive_by: bool = False,
) -> Mixed | None:
    """The best trip that uses a bus and a train or metro. `start` is when they set off, or when
    they must be there. Raises NoBusData without a timetable."""
    if not any(end.stops for end in ends):
        return None
    if not arrive_by:
        return await _from(buses, ends, start, now, mode, stations)
    first = await _from(buses, ends, max(now, start - timedelta(hours=2)), now, mode, stations)
    if not first or first.ends > start:
        return None
    # Set off as late as we can, by the same stations. The next bus may be a while, so try a
    # few times
    latest = start - (first.ends - first.starts)
    tries = {max(now, latest - n * STEP) for n in range(4)}
    found = await asyncio.gather(
        *(_from(buses, ends, when, now, mode, stations, first.journey) for when in tries)
    )
    in_time = [trip for trip in (first, *found) if trip and trip.ends <= start]
    return max(in_time, key=lambda trip: (trip.starts, trip.ends))


async def _from(
    buses: Buses,
    ends: tuple[End, End],
    start: datetime,
    now: datetime,
    mode: str,
    stations: Stations,
    like: Journey | None = None,
) -> Mixed | None:
    """The soonest to arrive. With `like`, only between the same two stations as that one."""
    origin, destination = ends
    firsts, lasts = _stations(buses, ends, mode, stations)
    if like:
        firsts = {like.origin: firsts[like.origin]}
        lasts = {like.destination: lasts[like.destination]}
    reach: dict[str, tuple[datetime, list[Bus]]] = {}  # station -> when they can be there
    for station, near in firsts.items():
        if not near:
            reach[station] = start + timedelta(minutes=origin.walks[station]), []
            continue
        found = await buses.next(origin.stops, near, None, start, now)
        found = [bus for bus in found if bus.departs - _minutes(bus.walk_before) >= start]
        if found:
            reach[station] = min(_gets_in(bus) for bus in found) + TO_TRAIN, found
    answers = await asyncio.gather(
        *(
            alerts.journeys(
                (station,), tuple(lasts), ready, mode, stations=stations, now=now, count=3
            )
            for station, (ready, _) in reach.items()
            if set(lasts) - {station}
        )
    )
    journeys = [
        j
        for found, _ in answers
        for j in found
        # A long walk between stations is for the planner's own trips
        if j.starts >= reach[j.origin][0] and max(j.walk_before, j.walk_after) <= LONGEST_WALK
    ]
    if not journeys:
        return None
    onward = {}
    for station, near in lasts.items():
        arrivals = [j.ends for j in journeys if j.destination == station]
        if near and arrivals:
            onward[station] = await buses.next(near, destination.stops, None, min(arrivals), now)

    # Ask for live times only for trains we would show: requests are limited
    known: dict[Ride, Status | None] = {}
    while True:
        trips = [
            trip
            for j in journeys
            if (trip := _join(j, start, reach[j.origin][1], onward, ends, known))
        ]
        if not trips:
            return None
        best = min(trips, key=lambda t: (t.ends + t.vehicles * PER_CHANGE, start - t.starts))
        train = best.journey.rides[0]
        if train in known:
            rides = tuple(replace(ride, every=metro.every(ride)) for ride in best.journey.rides)
            return replace(best, journey=replace(best.journey, rides=rides))
        known[train] = (await railradar.statuses([train], now)).get(train)


def _join(
    journey: Journey,
    start: datetime,
    before: list[Bus],
    onward: dict[str, list[Bus]],
    ends: tuple[End, End],
    known: dict[Ride, Status | None],
) -> Mixed | None:
    """The train with the last bus that catches it, and the first bus after it."""
    status = known.get(journey.rides[0])
    if status and (status.cancelled or status.gone):
        return None
    late = _minutes(status.delay if status and status.live else 0)
    leaves, arrives = journey.starts + late, journey.ends
    if len(journey.rides) == 1:
        arrives += late
    elif late > timedelta(0) and _tight(journey, late):
        return None
    walk_before = walk_after = 0
    bus = after = None
    if before:
        catch = [b for b in before if _gets_in(b) + TO_TRAIN <= leaves]
        if not catch:
            return None
        bus = max(catch, key=lambda b: (b.departs - _minutes(b.walk_before), b.live))
        starts = bus.departs - _minutes(bus.walk_before)
    else:
        walk_before = ends[0].walks[journey.origin]
        starts = leaves - _minutes(walk_before)
        if starts < start.replace(second=0, microsecond=0):
            return None
    if journey.destination in onward:
        catch = [
            b
            for b in onward[journey.destination]
            if b.departs - _minutes(b.walk_before) >= arrives + TO_BUS
        ]
        if not catch:
            return None
        after = min(catch, key=_gets_in)
        arrives = _gets_in(after)
    else:
        walk_after = ends[1].walks[journey.destination]
        arrives += _minutes(walk_after)
    if not (bus or after):
        return None
    return Mixed(starts, arrives, journey, bus, after, walk_before, walk_after, status)


def _stations(
    buses: Buses, ends: tuple[End, End], mode: str, stations: Stations
) -> tuple[dict[str, BusStops | None], ...]:
    """The stations to try at each end, with their bus stops, or None if they walk there."""
    count = TRIED_BOTH if all(end.stops for end in ends) else TRIED
    kinds = [feed for feed, kind in FEEDS.items() if mode in ("any", kind)]
    found = []
    for end, other, back in ((*ends, False), (*reversed(ends), True)):
        if not end.stops:
            found.append(dict.fromkeys(end.walks))
            continue
        towards = [stations.where[s] for s in other.walks if s in stations.where] or buses.where(
            other.stops
        )
        links = {
            station: (minutes, near)
            for station, (minutes, near) in buses.links(end.stops, back).items()
            if station in stations.where
            and station.split(":")[0] in kinds
            and minutes <= LONGEST_RIDE
        }

        def cost(station: str, links=links, towards=towards) -> float:
            rest = min(km(stations.where[station], place) for place in towards)
            return links[station][0] + rest * RAIL_MINUTES

        best = sorted(links, key=cost)[:count] if towards else []
        found.append({station: links[station][1] for station in best})
    return tuple(found)


def _tight(journey: Journey, late: timedelta) -> bool:
    """Whether a late first train misses the next one."""
    first, second = journey.rides[:2]
    walk = _minutes(journey.walks[0] if journey.walks else 0)
    return first.arrives + late + walk + _minutes(2) > second.departs


def _gets_in(bus: Bus) -> datetime:
    return bus.arrives + _minutes(bus.walk_after)


def _minutes(count: float) -> timedelta:
    return timedelta(minutes=count)
