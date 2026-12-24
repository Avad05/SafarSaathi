"""Answer one understood question. Every channel uses this."""

import asyncio
from datetime import datetime, timedelta

from app.replies import render
from app.replies.render import say
from app.stops.resolver import Place, Stations
from app.transit import otp
from app.transit.otp import IST, Departure, Journey, Ride
from app.transit.railradar import LOOK_BACK, Status, railradar
from app.understanding.schema import Query, When

SHOWN = 3
SHOWN_ON_BOARD = 6
Statuses = dict[Ride | Departure, Status]


async def answer(query: Query, stations: Stations, now: datetime | None = None) -> str:
    now = now or datetime.now(IST)
    reply = await _answer(query, stations, now)
    heard = [say("heard", query.language, text=query.heard)] if query.heard else []
    return "\n\n".join([*heard, reply])


async def _answer(query: Query, stations: Stations, now: datetime) -> str:
    language = query.language
    simple = {
        "help": "help",
        "out_of_scope": "off_topic",
        "nearest_stop": "not_yet",
        "set_reminder": "not_yet",
        "service_alert": "not_yet",
    }
    if query.intent in simple:
        return say(simple[query.intent], language)
    if query.mode == "bus" or query.route:
        return say("no_bus", language)
    if not query.origin:
        return say("ask_origin", language)
    if not query.destination and query.intent == "plan_trip":
        return say("ask_destination", language)

    mode = query.mode
    places: list[Place] = []
    for name in filter(None, (query.origin, query.destination)):
        place = stations.find(name, mode)
        if not place and (place := stations.find(name)):
            mode = "any"  # "train to Versova": there is only a metro station
        if not place:
            return say("unknown", language, name=name)
        places.append(place)

    try:
        if len(places) == 1:
            return await _board(places[0], query, stations, now)
        if set(places[0].stops) & set(places[1].stops):
            return say("same", language)
        return await _trip(*places, mode, query, stations, now)
    except otp.PlannerDown:
        return say("down", language)


async def _board(place: Place, query: Query, stations: Stations, now: datetime) -> str:
    start = start_time(query.time, now)
    # Trains that are late may still be on their way, so look back a little too
    late, later = await asyncio.gather(
        otp.departures(place.stops, start - LOOK_BACK, 20),
        otp.departures(place.stops, start, 12),
    )
    names = {stations.name(stop, "en") for stop in place.stops}
    found = [d for d in dict.fromkeys(late + later) if d.towards not in names]  # not ending here
    statuses = await railradar.statuses(found, now)
    cancelled = [d for d in found if _cancelled(d, statuses) and d.departs >= start]
    found = [d for d in found if can_catch(d, statuses, start)]
    if not found:
        return say("no_route", query.language)
    found = sorted(found, key=lambda d: leaves(d, statuses))[:SHOWN_ON_BOARD]
    station = stations.name(place.stops[0], query.language)
    cancelled = [d for d in cancelled if d.departs <= found[-1].departs]
    return render.board(station, found, statuses, cancelled, now, stations, query.language)


async def _trip(
    origin: Place, destination: Place, mode: str, query: Query, stations: Stations, now: datetime
) -> str:
    start = start_time(query.time, now)
    arrive_by = query.time.type == "arrive_by" and query.time.value is not None
    searches = [otp.journeys(origin.stops, destination.stops, start, mode, arrive_by)]
    if not arrive_by and mode != "metro":
        # Trains that are late may still be on their way, so look back a little too
        searches.append(
            otp.journeys(origin.stops, destination.stops, start - LOOK_BACK, mode, count=12)
        )
    found = list(dict.fromkeys(j for result in await asyncio.gather(*searches) for j in result))
    statuses = await railradar.statuses([j.rides[0] for j in found], now)
    direct_only = query.intent == "next_arrival"
    chosen = choose(found, statuses, start if not arrive_by else now, direct_only, arrive_by)
    if not chosen:
        return say("no_route", query.language)
    cancelled = [
        j.rides[0]
        for j in found
        if _cancelled(j.rides[0], statuses)
        and now <= j.rides[0].departs <= chosen[-1].rides[0].departs
    ]
    return render.journeys(
        chosen, statuses, list(dict.fromkeys(cancelled)), now, stations, query.language
    )


def start_time(time: When, now: datetime) -> datetime:
    """The time asked for, today or, if that has passed, tomorrow."""
    if time.type == "now" or not time.value:
        return now
    try:
        asked = datetime.strptime(time.value, "%H:%M")
    except ValueError:
        return now
    when = now.replace(hour=asked.hour, minute=asked.minute, second=0, microsecond=0)
    return when if when >= now else when + timedelta(days=1)


def _cancelled(train: Ride | Departure, statuses: Statuses) -> bool:
    return train in statuses and statuses[train].cancelled


def delay(train: Ride | Departure, statuses: Statuses) -> timedelta:
    """How late it is, or nothing if we have no live data."""
    status = statuses.get(train)
    return timedelta(minutes=status.delay if status and status.live else 0)


def leaves(train: Ride | Departure, statuses: Statuses) -> datetime:
    return train.departs + delay(train, statuses)


def can_catch(train: Ride | Departure, statuses: Statuses, start: datetime) -> bool:
    status = statuses.get(train)
    if status and (status.cancelled or status.gone):
        return False
    return leaves(train, statuses) >= start.replace(second=0, microsecond=0)


def choose(
    found: list[Journey],
    statuses: Statuses,
    start: datetime,
    direct_only: bool,
    arrive_by: bool,
) -> list[Journey]:
    """The few worth showing, soonest to arrive first, allowing for delays."""
    found = [j for j in found if can_catch(j.rides[0], statuses, start)]
    # A late first train can miss the next one: show those only if there is nothing better
    found = [j for j in found if not render.misses_change(j, statuses)] or found
    direct = [j for j in found if len(j.rides) == 1]
    if direct_only and direct:
        found = direct
    if arrive_by:
        found = sorted(found, key=lambda j: j.rides[0].departs, reverse=True)[:SHOWN]
        return found[::-1]

    def ends(journey: Journey) -> datetime:
        late = delay(journey.rides[0], statuses) if len(journey.rides) == 1 else timedelta(0)
        return journey.ends + late

    kept: list[Journey] = []
    for journey in sorted(found, key=lambda j: (ends(j), len(j.rides))):
        # Leaving earlier but arriving later than one we already show helps nobody
        leaving = leaves(journey.rides[0], statuses)
        if all(leaving > leaves(k.rides[0], statuses) for k in kept):
            kept.append(journey)
    return kept[:SHOWN]
