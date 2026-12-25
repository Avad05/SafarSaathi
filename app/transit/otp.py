"""Ask OpenTripPlanner for departures and journeys. Every time we show comes from here."""

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

import httpx

from app.config import settings

IST = timezone(timedelta(hours=5, minutes=30))

# Buses are answered by buses.py: with them, the planner needs more memory than our laptops have,
# and their travel times in the timetable are wrong (section 2.1 of the plan)
MODES = {"train": ["RAIL"], "metro": ["SUBWAY", "MONORAIL"]}
MODES["any"] = MODES["train"] + MODES["metro"]

PLAN = """
query ($from: PlanLabeledLocationInput!, $to: PlanLabeledLocationInput!,
       $when: PlanDateTimeInput!, $modes: PlanModesInput!, $via: [PlanViaLocationInput!],
       $pref: PlanPreferencesInput, $first: Int, $last: Int) {
  planConnection(origin: $from, destination: $to, dateTime: $when, modes: $modes, via: $via,
                 preferences: $pref, first: $first, last: $last) {
    edges { node {
      start end
      legs {
        mode duration headsign
        start { scheduledTime } end { scheduledTime }
        from { name stop { gtfsId } } to { name stop { gtfsId } }
        route { shortName longName }
        trip { tripShortName }
      }
    } }
  }
}
"""

BOARD = """
query ($id: String!, $count: Int!, $from: Long!) {
  station(id: $id) { ...board }
  stop(id: $id) { ...board }
}
fragment board on Stop {
  gtfsId
  stoptimesWithoutPatterns(
    startTime: $from, numberOfDepartures: $count, omitNonPickups: true, timeRange: 14400
  ) {
    serviceDay scheduledDeparture headsign
    trip { tripShortName route { shortName longName } }
  }
}
"""


class PlannerDown(Exception):
    pass


@dataclass(frozen=True)
class Ride:
    mode: str
    line: tuple[str | None, str | None]  # short and long name
    towards: str
    origin: str
    destination: str
    departs: datetime
    arrives: datetime
    number: str | None = None  # train number
    stop: str = ""  # stop ID where we board
    every: int | None = None  # minutes apart, if it has no fixed time
    get_off: str = ""  # stop ID


@dataclass(frozen=True)
class Journey:
    starts: datetime
    ends: datetime
    rides: tuple[Ride, ...]
    origin: str  # stop IDs, as asked for
    destination: str
    walk_before: int  # minutes to the first ride, and from the last one
    walk_after: int
    walks: tuple[int, ...] = ()  # and before each ride after the first


@dataclass(frozen=True)
class Departure:
    line: tuple[str | None, str | None]
    towards: str
    departs: datetime
    number: str | None = None
    stop: str = ""
    every: int | None = None  # minutes apart, if it has no fixed time


async def ask(query: str, **variables) -> dict:
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                settings.otp_url, json={"query": query, "variables": variables}
            )
        body = response.raise_for_status().json()
    except (httpx.HTTPError, ValueError) as error:
        raise PlannerDown(type(error).__name__) from error
    if body.get("errors"):
        raise PlannerDown(body["errors"][0]["message"])
    return body["data"]


def _line(route: dict) -> tuple[str | None, str | None]:
    return route["shortName"], route["longName"]


def _walk(leg: dict) -> int:
    return round(leg["duration"] / 60) if leg["mode"] == "WALK" else 0


def _walks(legs: list[dict]) -> tuple[int, ...]:
    """Minutes on foot before each ride after the first."""
    walks, walked = [], 0
    for leg in legs:
        if leg["mode"] == "WALK":
            walked += _walk(leg)
        else:
            walks.append(walked)
            walked = 0
    return tuple(walks[1:])


def _journey(node: dict, origin: str, destination: str) -> Journey:
    return Journey(
        datetime.fromisoformat(node["start"]).astimezone(IST),
        datetime.fromisoformat(node["end"]).astimezone(IST),
        tuple(
            Ride(
                leg["mode"],
                _line(leg["route"]),
                leg["headsign"] or leg["to"]["name"],
                leg["from"]["name"],
                leg["to"]["name"],
                datetime.fromisoformat(leg["start"]["scheduledTime"]).astimezone(IST),
                datetime.fromisoformat(leg["end"]["scheduledTime"]).astimezone(IST),
                leg["trip"]["tripShortName"],
                leg["from"]["stop"]["gtfsId"],
                get_off=(leg["to"].get("stop") or {}).get("gtfsId", ""),
            )
            for leg in node["legs"]
            if leg["mode"] != "WALK"
        ),
        origin,
        destination,
        _walk(node["legs"][0]),
        _walk(node["legs"][-1]),
        _walks(node["legs"]),
    )


def _stay_on(journey: Journey) -> Journey:
    """Two rides on the same metro line, one straight after the other, are one ride."""
    rides, walks = [], []
    for ride, walk in zip(journey.rides, (0, *journey.walks), strict=True):
        last = rides[-1] if rides else None
        same = last and (last.line, last.towards) == (ride.line, ride.towards)
        if same and last.destination == ride.origin and not walk and ride.mode != "RAIL":
            rides[-1] = replace(
                last, destination=ride.destination, arrives=ride.arrives, get_off=ride.get_off
            )
        else:
            rides.append(ride)
            walks.append(walk)
    return replace(journey, rides=tuple(rides), walks=tuple(walks[1:]))


def _walking(journey: Journey) -> int:
    return journey.walk_before + journey.walk_after


async def journeys(
    origins: tuple[str, ...],
    destinations: tuple[str, ...],
    when: datetime,
    mode: str = "any",
    arrive_by: bool = False,
    count: int = 5,
    via: tuple[str, ...] = (),
    get_off: bool = False,
    without: tuple[str, ...] = (),
) -> list[Journey]:
    """Journeys between any of these stops, best first: soonest to arrive, or last to leave.

    With `via`, only those that stop at one of these on the way, on board or to change.
    With `get_off`, they get off there. Staying on board makes the planner fail (2.10) at stations
    whose metro has no fixed times, so there we ask this way and join the two rides again.
    `without` are lines (route IDs) not to use."""

    def location(stop_id: str) -> dict:
        return {"location": {"stopLocation": {"stopLocationId": stop_id}}}

    through = None
    if via:
        stops = {"label": "via", "stopLocationIds": list(via)}
        through = [{"visit": stops} if get_off else {"passThrough": stops}]
    avoid = (
        {"transit": {"filters": [{"exclude": [{"routes": list(without)}]}]}} if without else None
    )
    limit = {"last": count} if arrive_by else {"first": count}
    key = "latestArrival" if arrive_by else "earliestDeparture"
    pairs = [(a, b) for a in origins for b in destinations if a != b]
    answers = await asyncio.gather(
        *(
            ask(
                PLAN,
                **{"from": location(a), "to": location(b), "when": {key: when.isoformat()}},
                modes={"transit": {"transit": [{"mode": m} for m in MODES[mode]]}},
                via=through,
                pref=avoid,
                **limit,
            )
            for a, b in pairs
        )
    )
    found: dict[tuple[Ride, ...], Journey] = {}
    for (a, b), answer in zip(pairs, answers, strict=True):
        for edge in answer["planConnection"]["edges"]:
            journey = _journey(edge["node"], a, b)
            if get_off:
                journey = _stay_on(journey)
            same = found.get(journey.rides)
            # The same trains can be reached from both of Dadar's stations: keep the shorter walk
            if journey.rides and (not same or _walking(journey) < _walking(same)):
                found[journey.rides] = journey
    if arrive_by:
        return sorted(found.values(), key=lambda j: (j.starts, -len(j.rides)), reverse=True)
    return sorted(found.values(), key=lambda j: (j.ends, len(j.rides)))


async def departures(stops: tuple[str, ...], when: datetime, count: int) -> list[Departure]:
    """Departures from any of these stops, from this time on."""
    start = int(when.timestamp())
    answers = await asyncio.gather(
        *(ask(BOARD, id=stop, count=count, **{"from": start}) for stop in stops)
    )
    found = set()
    for answer in answers:
        board = answer["stop"] or answer["station"]
        for t in board["stoptimesWithoutPatterns"] if board else []:
            found.add(
                Departure(
                    _line(t["trip"]["route"]),
                    t["headsign"] or "",
                    datetime.fromtimestamp(t["serviceDay"] + t["scheduledDeparture"], IST),
                    t["trip"]["tripShortName"],
                    board["gtfsId"],
                )
            )
    return sorted(found, key=lambda d: d.departs)
