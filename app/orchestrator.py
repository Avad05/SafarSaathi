"""Answer one understood question. Every channel uses this."""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.replies import render
from app.replies.render import say
from app.sessions.store import Session
from app.stops.resolver import Place, Stations
from app.transit import otp
from app.transit.buses import Bus, NoBusData, buses
from app.transit.otp import IST, Departure, Journey, Ride
from app.transit.railradar import LOOK_BACK, Status, railradar
from app.understanding.schema import Query, When

SHOWN = 3
SHOWN_WAYS = 2
SHOWN_ON_BOARD = 6
SHOWN_BUSES = 6
WORTH_CHANGING = timedelta(minutes=10)  # how much sooner a trip with a change must arrive
Statuses = dict[Ride | Departure, Status]


async def answer(
    query: Query, stations: Stations, session: Session | None = None, now: datetime | None = None
) -> str:
    """`session` holds the chat's last question, and is updated for the next one."""
    now = now or datetime.now(IST)
    session = session or Session()
    session.buttons = []
    reply = await _answer(query, stations, session, now)
    heard = [say("heard", query.language, text=query.heard)] if query.heard else []
    return "\n\n".join([*heard, reply])


async def _answer(query: Query, stations: Stations, session: Session, now: datetime) -> str:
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
    if query.route and query.mode == "any":
        query = query.model_copy(update={"mode": "bus"})
    later = query.time.type == "later"
    query = session.add(query, now)
    if not query.origin:
        session.ask_for("origin")
        return say("ask_origin", language)
    if not query.destination and query.intent == "plan_trip":
        session.ask_for("destination")
        return say("ask_destination", language)

    arrive_by = query.time.type == "arrive_by" and query.time.value is not None
    start = start_time(query.time, session.time_given)
    if later and session.shown_until:
        arrive_by, start = False, session.shown_until + timedelta(minutes=1)
    if not arrive_by:
        start = max(start, now, session.not_before or now)
    if query.mode == "bus":
        return await _buses(start, arrive_by, query, stations, session, now)

    mode = query.mode
    places: list[Place] = []
    for which in ("origin", "destination"):
        name = getattr(query, which)
        if not name:
            continue
        place = stations.find(name, mode)
        if not place and (place := stations.find(name)):
            mode = "any"  # "train to Versova": there is only a metro station
        if not place and query.mode == "any" and _is_bus_stop(name, stations):
            return await _buses(start, arrive_by, query, stations, session, now)
        if not place:
            session.ask_for(which)
            return say("unknown", language, name=name)
        places.append(place)

    try:
        if len(places) == 1:
            return await _board(places[0], start, language, stations, session, now)
        if set(places[0].stops) & set(places[1].stops):
            session.ask_for("destination")
            return say("same", language)
        return await _trip(*places, mode, start, arrive_by, query, stations, session, now)
    except otp.PlannerDown:
        return say("down", language)


def _is_bus_stop(name: str, stations: Stations) -> bool:
    try:
        return buses.find(name, stations) is not None
    except NoBusData:
        return False


async def _buses(
    start: datetime,
    arrive_by: bool,
    query: Query,
    stations: Stations,
    session: Session,
    now: datetime,
) -> str:
    """Direct buses only."""
    language, places, titles = query.language, [], []
    try:
        for which in ("origin", "destination"):
            name = getattr(query, which)
            if not name:
                continue
            place = buses.find(name, stations)
            if not place:
                session.ask_for(which)
                return say("unknown_stop", language, name=name)
            places.append(place)
            titles.append(stations.name(place.station, language) if place.station else name)
        if len(places) == 2 and places[0].stops.keys() == places[1].stops.keys():
            session.ask_for("destination")
            return say("same", language)
        until = start if arrive_by else None
        if until:
            start = max(now, until - timedelta(hours=3))
        destination = places[1] if len(places) == 2 else None
        found = await buses.next(places[0], destination, query.route, start, now, until)
    except NoBusData:
        return say("no_bus", language)
    by_train = ["train"] if destination and all(place.station for place in places) else []
    if not found:
        session.buttons = by_train
        return say("no_direct_bus" if destination else "no_buses", language)
    session.buttons = ["later", *(["back"] if destination else []), *by_train]
    shown = found[-SHOWN_BUSES:] if arrive_by else found[:SHOWN_BUSES]
    session.shown_until = shown[-1].departs
    session.arrives = shown[0].arrives
    if not any(bus.live for bus in shown) and not arrive_by:
        shown += [bus for bus in found if bus.live][:1]  # the one we are surest of
    return render.buses(titles, shown, now, language) + _way_back_note(session, now, language)


def _way_back_note(session: Session, now: datetime, language: str) -> str:
    if not session.not_before or session.not_before <= now:
        return ""
    return "\n\n" + say("way_back", language, t=f"{session.not_before:%H:%M}")


async def _board(
    place: Place,
    start: datetime,
    language: str,
    stations: Stations,
    session: Session,
    now: datetime,
) -> str:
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
        return say("no_route", language)
    found = sorted(found, key=lambda d: leaves(d, statuses))[:SHOWN_ON_BOARD]
    session.shown_until = leaves(found[-1], statuses)
    session.buttons = ["later"]
    station = stations.name(place.stops[0], language)
    cancelled = [d for d in cancelled if d.departs <= found[-1].departs]
    return render.board(station, found, statuses, cancelled, now, stations, language)


@dataclass(frozen=True)
class ByBus:
    exists: bool = False  # some direct bus makes this trip, now or later
    compared: bool = False
    found: list[Bus] = field(default_factory=list)


async def _by_bus(
    names: list[str], stations: Stations, start: datetime, now: datetime, compare: bool
) -> ByBus:
    """Direct buses for a trip we are answering by train and metro."""
    try:
        places = [buses.find(name, stations) for name in names]
        if not all(places) or not buses.direct(*places, start):
            return ByBus(compared=compare)
        found = await buses.next(*places, None, start, now) if compare else []
        return ByBus(True, compare, found)
    except NoBusData:
        return ByBus()


def quickest_bus(found: list[Bus], start: datetime, before: datetime) -> Bus | None:
    """A bus that gets there sooner. A live one if we can, as the others may never come."""

    def gets_in(bus: Bus) -> datetime:
        return bus.arrives + timedelta(minutes=bus.walk_after)

    options = [
        bus
        for bus in found
        if bus.departs - timedelta(minutes=bus.walk_before) >= start.replace(second=0)
        and gets_in(bus) < before
    ]
    return min(options, key=lambda bus: (not bus.live, gets_in(bus)), default=None)


async def _trip(
    origin: Place,
    destination: Place,
    mode: str,
    start: datetime,
    arrive_by: bool,
    query: Query,
    stations: Stations,
    session: Session,
    now: datetime,
) -> str:
    searches = [otp.journeys(origin.stops, destination.stops, start, mode, arrive_by)]
    if not arrive_by and mode != "metro":
        # Trains that are late may still be on their way, so look back a little too
        searches.append(
            otp.journeys(origin.stops, destination.stops, start - LOOK_BACK, mode, count=12)
        )
    direct_only = query.intent == "next_arrival"
    compare = query.mode == "any" and not direct_only and not arrive_by
    found = list(dict.fromkeys(j for result in await asyncio.gather(*searches) for j in result))
    statuses = await railradar.statuses([j.rides[0] for j in found], now)
    chosen = choose(found, statuses, start if not arrive_by else now, direct_only, arrive_by)
    names = [query.origin, query.destination]
    if chosen:
        # "Airport" is two terminals: compare with buses to the one this trip goes to
        names = [stations.name(stop, "en") for stop in (chosen[0].origin, chosen[0].destination)]
    by_bus = await _by_bus(names, stations, start, now, compare and bool(chosen))
    if not chosen:
        session.buttons = ["bus"] if by_bus.exists else []
        return say("no_route", query.language)
    session.buttons = ["later", "back", *(["bus"] if by_bus.exists else [])]
    session.shown_until = max(leaves(j.rides[0], statuses) for j in chosen)
    session.arrives = arrives(chosen[0], statuses)
    cancelled = [
        j.rides[0]
        for j in found
        if _cancelled(j.rides[0], statuses)
        and now <= j.rides[0].departs <= max(c.rides[0].departs for c in chosen)
    ]
    quicker = faster(found, chosen, statuses, start) if direct_only and not arrive_by else None
    reply = render.journeys(
        chosen,
        quicker,
        statuses,
        list(dict.fromkeys(cancelled)),
        now,
        stations,
        query.language,
        arrive_by,
        by_bus.compared,
        quickest_bus(by_bus.found, start, session.arrives),
    )
    return reply + _way_back_note(session, now, query.language)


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


def arrives(journey: Journey, statuses: Statuses) -> datetime:
    late = delay(journey.rides[0], statuses) if len(journey.rides) == 1 else timedelta(0)
    return journey.ends + late


def can_catch(train: Ride | Departure, statuses: Statuses, start: datetime) -> bool:
    status = statuses.get(train)
    if status and (status.cancelled or status.gone):
        return False
    return leaves(train, statuses) >= start.replace(second=0, microsecond=0)


def can_make(journey: Journey, statuses: Statuses, start: datetime) -> bool:
    """Whether they can still catch the first train, including any walk to it."""
    if not can_catch(journey.rides[0], statuses, start):
        return False
    if journey.walk_before < render.SHORT_WALK:
        return True
    set_off = journey.starts + delay(journey.rides[0], statuses)
    return set_off >= start.replace(second=0, microsecond=0)


def choose(
    found: list[Journey],
    statuses: Statuses,
    start: datetime,
    direct_only: bool,
    arrive_by: bool,
) -> list[Journey]:
    """The few worth showing, best first: soonest to arrive, or last to leave. Allows for delays."""
    found = [j for j in found if can_make(j, statuses, start)]
    # A late first train can miss the next one: show those only if there is nothing better
    found = [j for j in found if not render.misses_change(j, statuses)] or found
    direct = [j for j in found if len(j.rides) == 1]
    if direct_only and direct:
        found = direct
    if arrive_by:
        return _few_ways(sorted(found, key=lambda j: j.rides[0].departs, reverse=True))

    kept: list[Journey] = []
    for journey in sorted(found, key=lambda j: (arrives(j, statuses), len(j.rides))):
        # Leaving earlier but arriving later than one we already show helps nobody
        leaving = leaves(journey.rides[0], statuses)
        if all(leaving > leaves(k.rides[0], statuses) for k in kept):
            kept.append(journey)
    return _few_ways(kept)


def _few_ways(best_first: list[Journey]) -> list[Journey]:
    """Too many different ways to go are hard to take in."""
    ways = list(dict.fromkeys(render.way(j) for j in best_first[:SHOWN]))[:SHOWN_WAYS]
    return [j for j in best_first[:SHOWN] if render.way(j) in ways]


def faster(
    found: list[Journey], chosen: list[Journey], statuses: Statuses, start: datetime
) -> Journey | None:
    """A trip with changes that gets there well before the first direct train."""
    if len(chosen[0].rides) > 1:
        return None
    latest = arrives(chosen[0], statuses) - WORTH_CHANGING
    options = [
        j
        for j in found
        if len(j.rides) > 1
        and arrives(j, statuses) <= latest
        and can_make(j, statuses, start)
        and not render.misses_change(j, statuses)
    ]
    # Of those that arrive first, the one that leaves last
    options.sort(key=lambda j: leaves(j.rides[0], statuses), reverse=True)
    return min(options, key=lambda j: (arrives(j, statuses), len(j.rides)), default=None)
