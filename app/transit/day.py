"""A day out: several places, the order to visit them in, and how to get from each to the next.

The rides come from the same search as any other trip. This only holds the parts together."""

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from itertools import pairwise, permutations

from app.stops.landmarks import Spot, km
from app.stops.sights import Sight
from app.transit.buses import Bus
from app.transit.otp import Ride

MOST_STOPS = 6  # with more, there are too many orders to try, and too much to read
STAY = timedelta(hours=1)  # where they didn't say how long
ROAD = 1.3  # roads wind, so about a third more than a straight line
WALKABLE_KM = 1.5  # by road
SHORT_RIDE_KM = 6  # by road, where an auto can make more sense than a train
WORTH_AN_AUTO = timedelta(minutes=20)
LONGEST_WAIT = timedelta(minutes=90)
HOUR = timedelta(hours=1)
WAIT_KM = 10  # an hour in front of a closed door is as bad as this much more travel


@dataclass(frozen=True)
class Way:
    """How they get from one place to the next."""

    leaves: datetime
    arrives: datetime
    rides: tuple[Ride, ...] = ()
    before: Bus | None = None  # a bus before the rides, or alone
    after: Bus | None = None
    auto_before: timedelta | None = None  # to the first station
    auto_after: timedelta | None = None
    walk_before: int = 0  # minutes
    walk_after: int = 0
    on_foot: bool = False  # all the way
    by_auto: bool = False


@dataclass(frozen=True)
class Stop:
    name: str  # as we show it
    spot: Spot
    stay: timedelta | None = None  # nothing at the start and the end
    asked: str = ""  # as they said it
    sight: Sight | None = None  # if it is on our list of famous places

    @property
    def stays(self) -> timedelta:
        return self.stay or (self.sight.stay if self.sight else STAY)


@dataclass(frozen=True)
class Leg:
    start: Stop
    end: Stop
    way: Way
    visit: bool = True  # not the way home at the end
    begins: datetime | None = None  # when they can go in, if that is after they arrive
    problem: str = ""  # it is "closed" that day, "opens" later or "closes" too soon
    limit: time | None = None  # when it opens or closes

    @property
    def done(self) -> datetime:
        if not self.visit:
            return self.way.arrives
        return (self.begins or self.way.arrives) + self.end.stays


@dataclass
class Plan:
    legs: list[Leg]
    fare: int = 0  # for trains and metro
    chose_order: bool = False
    for_hours: bool = False  # a longer way, because of when the places are open
    picked: bool = False  # we chose the places too
    guessed_stay: str = ""  # a place where they didn't say how long
    unknown: list[str] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)
    too_far: list[str] = field(default_factory=list)  # from any station, such as an island
    too_late_for: datetime | None = None  # when they wanted to be done


def road_km(a: Spot, b: Spot) -> float:
    return ROAD * km((a.lat, a.lon), (b.lat, b.lon))


def best_order(
    start: Stop, stops: list[Stop], end: Stop | None, begins: datetime | None = None
) -> list[Stop]:
    """The order with the least distance. The order they said wins if it is as short. With
    `begins`, one in which the places are open goes first."""

    def distance(order: tuple[Stop, ...]) -> tuple[int, float]:
        whole = [start, *order, *([end] if end else [])]
        far = sum(road_km(a.spot, b.spot) for a, b in pairwise(whole))
        missed, waits = _missed(start, order, begins) if begins else (0, timedelta(0))
        return missed, round(far + waits / HOUR * WAIT_KM, 3)

    return list(min(permutations(stops), key=distance))


def _missed(start: Stop, order: tuple[Stop, ...], when: datetime) -> tuple[int, timedelta]:
    """How many places are closed when they get there, and how long they wait at the others."""
    missed, waits = 0, timedelta(0)
    for a, b in pairwise([start, *order]):
        far = road_km(a.spot, b.spot)
        arrives = when + timedelta(minutes=far * 12.5 if far <= WALKABLE_KM else 20 + 3 * far)
        begins, problem = arrives, ""
        if b.sight:
            begins, problem, _ = b.sight.visit(arrives, b.stays)
        missed += problem in ("closed", "closes")
        waits += begins - arrives
        when = begins + b.stays
    return missed, waits


def by_road(start: Spot, end: Spot, when: datetime) -> Way:
    """On foot if it is near, or else by auto or taxi."""
    far = road_km(start, end)
    near = far <= WALKABLE_KM
    minutes = far * 12.5 if near else 10 + far * 4
    takes = timedelta(minutes=max(5, 5 * round(minutes / 5)))
    return Way(when, when + takes, on_foot=near, by_auto=not near)


def better(ride: Way | None, road: Way, far: float, when: datetime) -> Way:
    """The train, metro or bus, unless there is none soon or a short auto ride saves a lot."""
    if not ride or ride.leaves - when > LONGEST_WAIT:
        return road
    if far <= SHORT_RIDE_KM and ride.arrives - road.arrives >= WORTH_AN_AUTO:
        return road
    return ride
