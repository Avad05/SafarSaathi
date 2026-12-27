"""Answer one understood question. Every channel uses this."""

import asyncio
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from app import privacy
from app.reminding import BEFORE, Shown, can_remind, first_in_time, nearest, remind
from app.replies import render
from app.replies.markup import bold, card
from app.replies.render import say
from app.sessions.reminders import reminders
from app.sessions.store import Session
from app.stops.landmarks import PIN, YOUR_LOCATION, Spot, is_here
from app.stops.resolver import FARTHEST_KM, FEEDS, Place, Stations
from app.stops.services import services
from app.stops.sights import Sight
from app.transit import mixed, otp
from app.transit.alerts import Alert, alerts, lines_in, station_id
from app.transit.buses import WALK_MINUTES, Bus, BusStops, NoBusData, buses
from app.transit.day import (
    MOST_STOPS,
    ROAD,
    WALKABLE_KM,
    Leg,
    Plan,
    Stop,
    Way,
    best_order,
    better,
    by_road,
    road_km,
)
from app.transit.fares import fares
from app.transit.metro import metro
from app.transit.mixed import End, Mixed
from app.transit.otp import IST, Departure, Journey, Ride
from app.transit.railradar import LOOK_AHEAD, LOOK_BACK, Status, railradar
from app.understanding.schema import Query, Visit, When

SHOWN = 3
VIA_COUNT = 12  # when trains are late, the first few may all miss their change
SHOWN_WAYS = 2
SHOWN_NOTICES = 2  # above a trip
SHOWN_ALERTS = 4
SHOWN_ON_BOARD = 6
SHOWN_BUSES = 6
SHOWN_LIVE = 2  # buses with a button to follow them
SHOWN_EACH_WAY = 3  # buses of one route, when they ask where it is
BY_BOAT = {
    "Elephanta Caves",
    "Global Pagoda",
    "Global Vipassana Pagoda",
    "Essel World",
}  # or a long way round by road
THE_CITY = {"mumbai", "bombay", "मुंबई", "मुम्बई"}
DAY_STARTS = 9  # if they name a day without a time
EVENING = 19  # from here on, places to see are for tomorrow
DAY_ENDS = 21
SHOWN_SIGHTS = 5
SIGHTS_IN_A_DAY = 4  # when we pick them
SHORT_WAIT = timedelta(minutes=15)  # in front of a closed door
FREE_TIME = timedelta(hours=8)  # when they ask us to plan a day
WEEK = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
SHOWN_NEARBY = 3  # from each station
SHOWN_NEARBY_BUSES = 3  # from each stop
NEAR_BUS_STOPS = 2
TRIED_BUS_STOPS = 6
IN_ALL_SERVICES = ("hospital", "police", "fire_station", "pharmacy", "toilet", "atm")
SHOWN_IN_ALL = {"hospital": 2}
NEARBY_KM = 2  # in a straight line
ASKED_KM = 15  # "nearest metro station", even if it is far
BUS_WINDOW = timedelta(hours=3)  # how long before the time they must arrive to look
WORTH_CHANGING = timedelta(minutes=10)  # how much sooner a trip with a change must arrive
MUCH_LATER = timedelta(minutes=45)  # by bus and train, compared with taking an auto
NEAR_BUS_KM = 1.3  # how far to look for a bus stop if there is none nearby
SAME_TRAIN = timedelta(minutes=3)  # "the 6:15" may be the 18:14 we showed
A_LINE = re.compile(r"(\bline|लाइन|लाईन|मार्ग)$", re.IGNORECASE)
Statuses = dict[Ride | Departure, Status]


async def answer(
    query: Query, stations: Stations, session: Session | None = None, now: datetime | None = None
) -> str:
    """`session` holds the chat's last question, and is updated for the next one."""
    now = now or datetime.now(IST)
    session = session or Session()
    session.buttons, session.places, session.unset, session.notices = [], [], [], []
    session.tickets, session.live, session.legs, session.way = [], [], [], None
    shown, session.trains = session.trains, []
    waiting = session.missing and session.question.intent == "set_reminder" and query.follow_up
    # A place alone can be the answer to what we asked about their day out
    asked = session.question.intent if session.missing and query.follow_up else None
    looking = query.intent == "sights" or (asked == "sights" and query.intent != "itinerary")
    if query.intent == "privacy":
        reply = render.privacy(query.language)
    elif query.intent == "delete_data":
        privacy.erase(session)
        reply = render.deleted(query.language)
    elif query.intent == "my_reminders" and query.minutes_before is None:
        reply = _my_reminders(query.language, session, now)
    elif query.intent in ("set_reminder", "my_reminders") or waiting:
        reply = await _remind(query, shown, stations, session, now)
    elif looking:
        reply = _suggest(query, stations, session, now)
    elif query.intent == "itinerary" or asked == "itinerary":
        reply = await _plan_day(query, stations, session, now)
    elif query.intent == "track":
        reply = await _track(query, shown, stations, session, now)
    else:
        reply = await _answer(query, stations, session, now)
        if session.chat is not None and can_remind(session.trains):
            session.buttons.append("remind")
    heard = [card(say("heard", query.language, text=query.heard))] if query.heard else []
    notices = sorted(dict.fromkeys(session.notices), key=lambda a: a.kind != "closed")
    notices = [render.alert(a, now, query.language, stations) for a in notices[:SHOWN_NOTICES]]
    return "\n\n".join([*heard, *notices, reply])


def _can_follow(found: list[Bus], language: str) -> list[tuple[str, str]]:
    """Buttons for the buses whose position we may know."""
    live = [bus for bus in found if bus.live and bus.trip][:SHOWN_LIVE]
    return [(render.follow_label(bus, language), f"{bus.trip}:{bus.stop}") for bus in live]


async def _track(
    query: Query, shown: Shown, stations: Stations, session: Session, now: datetime
) -> str:
    """Where a bus is now. No metro says where its trains are. For local trains, the live delay on
    the board is all there is."""
    language = query.language
    known = [what for what, _ in shown if isinstance(what, Bus) and what.live]
    if query.follow_up and known and not (query.route or query.origin):
        session.trains = shown
        return await _whereabouts(known, language, session, now)
    changes = {"intent": "next_arrival"}
    if query.route:
        # The other digits, so that it looks like the number on the bus
        changes["route"] = "".join(str(int(c)) if c.isdecimal() else c for c in query.route)
    if query.route and query.mode == "any":
        changes["mode"] = "bus"
    if query.route and query.destination == query.route:
        changes["destination"] = None  # Groq does this now and then
    query = query.model_copy(update=changes)
    if query.mode == "metro":
        reply = await _answer(query, stations, session, now)
        place = stations.find(session.question.origin or "", "metro")
        coming = metro.on_the_way(place.stops, now) if place else []
        return "\n\n".join([render.metro_whereabouts(coming, stations, language), reply])
    if query.mode != "bus":
        return await _answer(query, stations, session, now)
    if not (query.origin or session.is_near_pin(now)):
        if not query.route:
            session.start(query, now)
            session.ask_for("origin")
            return say("ask_route", language)
        try:
            running = await buses.running(query.route, now)
        except NoBusData:
            return say("no_bus", language)
        session.start(query, now)
        session.ask_for("origin")  # with it, we can say when the bus comes
        return render.running(query.route, running, SHOWN_EACH_WAY, now, language)
    reply = await _answer(query, stations, session, now)
    found = [what for what, _ in session.trains if isinstance(what, Bus)]
    live = [bus for bus in found if bus.live]
    if not live:
        return f"{say('not_sending', language)}\n\n{reply}" if found else reply
    return await _whereabouts(live, language, session, now)


async def _whereabouts(live: list[Bus], language: str, session: Session, now: datetime) -> str:
    seen = [await buses.track(bus.trip, bus.stop, now) for bus in live[:SHOWN_LIVE]]
    found = _can_follow([b for b, one in zip(live, seen, strict=False) if one], language)
    several = len(found) > 1  # one button needs no time
    session.live = found if several else [(say("btn_follow", language), code) for _, code in found]
    session.buttons = [b for b in session.buttons if b in ("later", "back")]
    seen = [one for one in seen if one]
    return render.whereabouts(seen, now, language) if seen else say("bus_lost", language)


def _place(name: str, stations: Stations) -> Stop | None:
    """A station, a landmark, a bus stop or their own location, as one point on the map."""
    if spot := _spot(name, stations):
        return Stop(name, spot)
    try:
        stops = buses.find(name, stations)
        found = buses.place(next(iter(stops.stops))) if stops else None
    except NoBusData:
        return None
    return Stop(name, Spot({"en": found[0]}, *found[1:], 1)) if found else None


def _served(spot: Spot, stations: Stations) -> bool:
    """Without this, we would send people to an island by auto."""
    if spot.names["en"] in BY_BOAT:
        return False
    if min(stations.nearest(spot, feed)[0][0] for feed in FEEDS) <= FARTHEST_KM:
        return True
    try:
        return bool(buses.near(spot, NEAR_BUS_KM))
    except NoBusData:
        return False


async def _plan_day(query: Query, stations: Stations, session: Session, now: datetime) -> str:
    """Several places in one outing, one after another."""
    language = query.language
    query = session.add_day(_with_pin_names(_without_the_city(query)), now)
    near_pin = session.is_near_pin(now)
    if near_pin:
        stations = stations.with_pin(session.pin)
    if not query.origin and near_pin:
        query = session.question = session.plan = query.model_copy(update={"origin": PIN})
    visits = [visit for visit in query.stops if visit.minutes != 0]
    picked = not visits
    if picked:
        start = _place(query.origin, stations) if query.origin else None
        if not start:
            return _suggest(query, stations, session, now)
        free = _free_time(query) or FREE_TIME
        found, time = _open_sights(query, None, start.spot, free, SIGHTS_IN_A_DAY, stations, now)
        visits = [Visit(place=s.spot.name(language)) for s in found if _served(s.spot, stations)]
        if not visits:
            session.ask_for("stops")
            return say("ask_stops", language, n=MOST_STOPS)
        query = query.model_copy(update={"stops": visits, "time": time})
        session.question = session.plan = query
    if not query.origin or (query.origin == PIN and not near_pin):
        session.ask_for("origin")
        return say("ask_origin", language)

    def named(name: str) -> Stop | None:
        sight = stations.sight(name)
        found = Stop(name, sight.spot) if sight else _place(name, stations)
        if not found:
            return None
        sight = sight or stations.sight(found.spot.names["en"])
        # The map has no Hindi or Marathi name for some places, but they may have used one
        theirs = language != "en" and language not in found.spot.names and not name.isascii()
        shown = name if theirs else render.place_name(found.spot, language)
        return replace(found, name=shown, asked=name, sight=sight)

    start = named(query.origin)
    if not start:
        session.ask_for("origin")
        return say("unknown", language, name=query.origin)
    end = named(query.destination) if query.destination else None
    stops, unknown = [], [query.destination] if query.destination and not end else []
    too_far = []
    for visit in visits:
        stop = named(visit.place)
        if stop and not _served(stop.spot, stations):
            too_far.append(stop.name)
        elif stop and stop.sight and stop.sight in [other.sight for other in stops]:
            continue  # one place by two names
        elif stop:
            stay = timedelta(minutes=visit.minutes) if visit.minutes else None
            stops.append(replace(stop, stay=stay))
        else:
            unknown.append(visit.place)
    if not stops:
        session.ask_for("stops")
        key, names = ("plan_unknown", unknown) if unknown else ("plan_far", too_far)
        ask = say("ask_stops", language, n=MOST_STOPS)
        return f"{say(key, language, x=', '.join(names))}\n\n{ask}"
    stops, left_out = stops[:MOST_STOPS], [stop.name for stop in stops[MOST_STOPS:]]
    guessed = next((stop.name for stop in stops if not stop.stay), "")
    until = start_time(query.time, now) if query.time.type == "arrive_by" else None
    if until and until.date() == now.date():
        when = now
    elif until:
        when = until.replace(hour=DAY_STARTS, minute=0)
    else:
        when = max(now, start_time(query.time, now))
    order = stops if query.in_order else best_order(start, stops, end, when)
    plan = Plan(
        [],
        chose_order=order != stops,
        for_hours=order != stops and order != best_order(start, stops, end),
        picked=picked,
        guessed_stay=guessed,
        unknown=unknown,
        left_out=left_out,
        too_far=too_far,
    )
    here = start
    for stop in [*order, *([end] if end else [])]:
        way = await _way(here, stop, when, stations, session, now)
        opening = ()
        if stop.sight and stop is not end:
            opening = stop.sight.visit(way.arrives, stop.stays)
            wait = opening[0] - way.arrives
            if wait > SHORT_WAIT:  # leave later instead
                way = await _way(here, stop, when + wait, stations, session, now)
                opening = max(opening[0], way.arrives), *opening[1:]
        leg = Leg(here, stop, way, stop is not end, *opening)
        plan.legs.append(leg)
        plan.fare += sum(ticket.price for ticket in fares.tickets(way.rides))
        when, here = leg.done, stop
    if until and when > until:
        plan.too_late_for = until
    session.legs = [
        (render.leg_label(number, leg, language), render.leg_code(leg))
        for number, leg in enumerate(plan.legs, 1)
    ]
    return render.plan(plan, now, stations, language)


def _without_the_city(query: Query) -> Query:
    """ "Plan my day in Mumbai" says nothing about where."""
    ends = {end: getattr(query, end) for end in ("origin", "destination")}
    changes = {end: None for end, name in ends.items() if (name or "").strip().lower() in THE_CITY}
    return query.model_copy(update=changes)


def _free_time(query: Query) -> timedelta | None:
    """How long they have. The AI may count half a day as 12 hours, and a whole one as 24."""
    if not query.minutes_free:
        return None
    if query.minutes_free >= 24 * 60:
        return FREE_TIME
    return timedelta(minutes=query.minutes_free) if query.minutes_free < 12 * 60 else FREE_TIME / 2


def _open_sights(
    query: Query,
    near: Spot | None,
    start: Spot | None,
    free: timedelta | None,
    most: int,
    stations: Stations,
    now: datetime,
) -> tuple[list[Sight], When]:
    """Famous places they can visit then, and when that is: tomorrow if it is late now."""

    def find(begins: datetime) -> list[Sight]:
        ends = begins + free if free else max(at(begins, DAY_ENDS), begins + timedelta(hours=2))
        return stations.sights.suggest(
            begins, until or ends, query.interest, near, most, served, free, start
        )

    def at(day: datetime, hour: int) -> datetime:
        return day.replace(hour=hour, minute=0, second=0, microsecond=0)

    def served(spot: Spot) -> bool:
        return _served(spot, stations)

    until = None
    if not stations.sights:
        return [], query.time
    if query.time.type == "arrive_by":
        until = start_time(query.time, now)
        begins = max(now, at(until, DAY_STARTS))
        return find(begins), query.time
    if query.time.type == "depart_at" or query.time.day not in (None, "today"):
        return find(max(now, start_time(query.time, now))), query.time
    begins = max(now, at(now, DAY_STARTS))
    found = find(begins) if now.hour < EVENING or query.time.day else []
    if not found and not query.time.day:
        begins = at(now + timedelta(days=1), DAY_STARTS)
        found = find(begins)
    if begins == now:
        return found, query.time
    day = "today" if begins.date() == now.date() else "tomorrow"
    return found, When(type="depart_at", value=f"{begins:%H:%M}", day=day)


def _suggest(query: Query, stations: Stations, session: Session, now: datetime) -> str:
    """Famous places to choose from. With where they start, we can plan the day."""
    language = query.language
    query = session.look(_with_pin_names(_without_the_city(query)), now)
    near_pin = session.is_near_pin(now)
    if near_pin:
        stations = stations.with_pin(session.pin)
    if query.origin == PIN and not near_pin:
        session.ask_for("origin")
        return say("share", language)
    near = _place(query.origin, stations) if query.origin else None
    if query.origin and not near:
        session.ask_for("origin")
        return say("unknown", language, name=query.origin)
    free = _free_time(query)
    spot = near.spot if near else None
    found, time = _open_sights(query, spot, None, free, SHOWN_SIGHTS, stations, now)
    if not found:
        session.looking = query
        return say("no_sights", language)
    # What they say next is about a day with these places
    can_go = [_served(sight.spot, stations) for sight in found]
    names = [sight.spot.name(language) for sight, can in zip(found, can_go, strict=True) if can]
    changes = {"intent": "itinerary", "stops": [Visit(place=name) for name in names]}
    day = query.model_copy(update={**changes, "origin": PIN if near_pin else None, "time": time})
    session.plan = session.start(day, now)
    if names and near_pin:
        session.buttons = ["day"]
    elif names:
        session.ask_for("origin")
    title = near.name if near else None
    if spot:
        title = "" if spot.names is YOUR_LOCATION else render.place_name(spot, language)
    shown = [
        render.Idea(
            sight,
            road_km(spot, sight.spot) if spot else None,
            can,
            sight.spot.names["en"] in BY_BOAT,
        )
        for sight, can in zip(found, can_go, strict=True)
    ]
    when = max(now, start_time(time, now))
    asks = bool(session.missing)
    return render.ideas(title, query.interest, shown, when, now, asks, language)


async def _way(
    start: Stop, end: Stop, when: datetime, stations: Stations, session: Session, now: datetime
) -> Way:
    """How to get to the next place: just what they would be told if they asked for this trip."""
    road = by_road(start.spot, end.spot, when)
    if road.on_foot:
        return road
    # Delays are only known for the next hours
    asked = Session(pin=session.pin, pin_time=session.pin_time, best_only=when - now > LOOK_AHEAD)
    await _answer(_trip_at(start.asked, end.asked, when, now, "en"), stations, asked, now)
    return better(asked.way, road, road_km(start.spot, end.spot), when)


def _trip_at(origin: str, destination: str, when: datetime, now: datetime, language: str) -> Query:
    day = "today" if when.date() == now.date() else WEEK[when.weekday()]
    soon = when - now < timedelta(minutes=1)
    time = When(type="now", value=None)
    return Query(
        heard=None,
        language=language,
        intent="plan_trip",
        origin=origin,
        destination=destination,
        via=None,
        mode="any",
        route=None,
        time=time if soon else When(type="depart_at", value=f"{when:%H:%M}", day=day),
        follow_up=False,
    )


async def one_leg(
    code: str, language: str, stations: Stations, session: Session, now: datetime | None = None
) -> str | None:
    """Every step from one place of a plan to the next. The button holds all that is needed, so it
    works all day, and we need not remember where they go."""
    now = now or datetime.now(IST)
    try:
        ends, minutes = code.split("@")
        spots = [tuple(map(float, end.split(","))) for end in ends.split(";")]
        when = datetime.fromtimestamp(int(minutes, 36) * 60, IST)
        (a, b), (c, d) = spots
    except (ValueError, OverflowError, OSError):
        return None
    names = [_name_at(*spot, stations) for spot in ((a, b), (c, d))]
    if names.count(None) > 1:
        return None
    if None in names:  # it was their own location
        lat, lon = spots[names.index(None)]
        session.share(Spot(YOUR_LOCATION, lat, lon, 3), now)
        names[names.index(None)] = PIN
    query = _trip_at(*names, max(when, now), now, language)
    return await answer(query, stations, session, now)


def _name_at(lat: float, lon: float, stations: Stations) -> str | None:
    """The name of the station, landmark or bus stop that is exactly here."""

    def same(where: tuple[float, float]) -> bool:
        return abs(where[0] - lat) < 0.00002 and abs(where[1] - lon) < 0.00002

    for stop, where in stations.where.items():
        if same(where):
            return stations.names[stop]["en"]
    if stations.sights and (sight := stations.sights.at(lat, lon)):
        return sight.spot.names["en"]
    if spot := stations.landmarks.at(lat, lon):
        return spot.names["en"]
    try:
        return buses.name_at(lat, lon)
    except NoBusData:
        return None


def _my_reminders(language: str, session: Session, now: datetime) -> str:
    found = reminders.of(session.chat) if session.chat is not None else []
    session.unset = [(render.cancel_label(r), r.id) for r in found]
    return render.my_reminders(found, now, language)


async def _remind(
    query: Query, shown: Shown, stations: Stations, session: Session, now: datetime
) -> str:
    """For the train they were just shown, or one we look for first, like any other question."""
    language, old = query.language, session.question
    if session.chat is None:
        return say("not_yet", language)
    waiting = session.missing and old.intent == "set_reminder" and query.follow_up
    before = query.minutes_before
    if waiting and before is None:
        before = old.minutes_before
    about_shown = shown and query.follow_up and not (waiting or query.via or query.route)
    if about_shown:
        ends = "origin", "destination"
        same = all(getattr(query, end) in (None, getattr(old, end)) for end in ends)
        about_shown = same and query.mode in ("any", old.mode)
    asked = start_time(query.time, now) if query.time.type == "depart_at" else None
    if about_shown and asked:
        about_shown = abs(nearest(shown, asked)[0].departs - asked) <= SAME_TRAIN
    if about_shown:
        session.trains = shown
    else:
        intent = "plan_trip" if query.time.type == "arrive_by" else "next_arrival"
        if waiting:
            session.question = old.model_copy(update={"intent": intent})
        reply = await _answer(query.model_copy(update={"intent": intent}), stations, session, now)
        session.buttons, session.places, session.tickets = [], [], []
        if session.missing:  # we asked for a place: go on with the reminder when it comes
            changes = {"intent": "set_reminder", "minutes_before": before}
            session.question = session.question.model_copy(update=changes)
        if not session.trains:
            return reply
        time = session.question.time
        asked = start_time(time, session.time_given) if time.type == "depart_at" else None
    early = BEFORE if before is None else before
    any_time = not asked and session.question.time.type != "arrive_by"
    if any_time and can_remind(session.trains) and not first_in_time(session.trains, early, now):
        # All we have leaves too soon, so look for the next one
        kept, trains = (session.question, session.time_given), session.trains
        when = now + timedelta(minutes=early + 3)
        time = When(type="depart_at", value=f"{when:%H:%M}")
        later = {"time": time, "follow_up": False, "intent": "next_arrival"}
        await _answer(kept[0].model_copy(update=later), stations, session, now)
        session.question, session.time_given = kept
        session.buttons, session.places, session.tickets = [], [], []
        session.trains = session.trains or trains
    reply, reminder_id = remind(
        session.trains, asked, before, session.chat, language, now, stations
    )
    if reminder_id:
        session.unset = [(say("btn_cancel", language), reminder_id)]
    return reply


async def _answer(query: Query, stations: Stations, session: Session, now: datetime) -> str:
    language = query.language
    simple = {
        "help": "help",
        "out_of_scope": "off_topic",
    }
    if query.intent in simple:
        return say(simple[query.intent], language)
    if query.intent == "service_alert":
        trip = _trip_in_doubt(query, stations, session)
        if not trip:
            return await _service(query, stations, now)
        reply = await _answer(trip, stations, session, now)
        if session.question.mode == "metro" and not (session.notices or session.missing):
            reply += f"\n\n{say('no_notices_short', language)}"
        return reply
    if query.route and query.mode == "any":
        query = query.model_copy(update={"mode": "bus"})
    later = query.time.type == "later"
    from_door, session.from_door = session.from_door, False
    old, follow_up = session.question, query.follow_up
    query = _with_pin_names(query)
    if session.missing and old.service and follow_up and not query.destination:
        query = query.model_copy(update={"service": query.service or old.service})
    if query.service:
        return _services(query, stations, session, now)
    if query.intent == "nearest_stop" and not (session.missing and query.follow_up):
        query = session.start(query, now)  # "nearest station" is not about the last trip
    else:
        query = session.add(query, now)
    near_pin = session.is_near_pin(now)
    # For "nearest bus stop to Dadar" either name can be the place
    named = query.destination if query.intent == "nearest_stop" else query.destination == PIN
    if near_pin and not query.origin and not named:
        query = session.question = query.model_copy(update={"origin": PIN})
    for which in ("origin", "destination"):
        # The way back to a pin is fine, but someone who says "here" later may have moved
        known = follow_up and session.pin and old and PIN in (old.origin, old.destination)
        if getattr(query, which) == PIN and not (near_pin or known):
            session.ask_for(which)
            query = session.question
            return say("share" if query.intent == "nearest_stop" else f"ask_{which}", language)
    if session.pin:
        stations = stations.with_pin(session.pin)
    if query.intent == "nearest_stop":
        return await _nearby(query.origin or query.destination, query, stations, session, now)
    if not query.origin:
        session.ask_for("origin")
        return say("ask_origin", language)
    anything = query.mode == "any" and query.intent == "next_arrival"
    if query.origin == PIN and not query.destination and anything:
        return await _nearby(PIN, query, stations, session, now)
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
        reply = await _buses(start, arrive_by, query, stations, session, now)
        note = f"{say('via_bus', language, x=query.via)}\n\n" if query.via else ""
        return note + reply

    mode = query.mode
    places: list[Place] = []
    for which in ("origin", "destination"):
        name = getattr(query, which)
        if not name:
            continue
        place = stations.find(name, mode)
        if not place and (place := stations.find(name)):
            mode = "any"  # "train to Versova": there is only a metro station
        # Alone, "Powai" is its bus stops, unless they asked for a train
        by_bus = query.mode == "any" and not query.destination and _is_bus_stop(name, stations)
        if not place and not by_bus:
            place = stations.near(name, mode)
            if not place and (place := stations.near(name)):
                mode = "any"
        if not place and query.mode == "any" and _is_bus_stop(name, stations):
            return await _buses(start, arrive_by, query, stations, session, now)
        if not place:
            session.ask_for(which)
            return _unknown("unknown", name, language)
        places.append(place)

    # Time to reach the station, unless they asked for the trains after those already shown
    ready = start
    if not arrive_by and (from_door or not later):
        ready += _access(places[0], places[0].stops[0], stations)
    try:
        if len(places) == 1:
            if places[0].spot:
                # Only the nearest station: a board mixing two would show trains they can't see
                places[0] = replace(places[0], stops=places[0].stops[:1])
            return await _board(places[0], ready, language, stations, session, now)
        if set(places[0].stops) & set(places[1].stops):
            if any(place.spot for place in places):
                return await _too_near(start, arrive_by, query, stations, session, now)
            session.ask_for("destination")
            return say("same", language)
        via = None
        if query.via:
            via = stations.find(query.via, mode) or stations.find(query.via)
            if not via:
                session.question = query.model_copy(update={"via": None})
                return say("unknown_via", language, name=query.via)
            if any(set(via.stops) & set(place.stops) for place in places):
                via = None  # every trip goes through its own ends
        return await _trip(
            *places, via, mode, start, ready, arrive_by, query, stations, session, now
        )
    except otp.PlannerDown:
        return say("down", language)


def _trip_in_doubt(query: Query, stations: Stations, session: Session) -> Query | None:
    """ "Are the trains from Dadar to Thane late?" is best answered with those trains."""
    named = [query.route, query.origin, query.destination]
    if query.mode in ("any", "metro") and any(lines_in(name) for name in named):
        return None
    old = session.question
    # The "Central line" is no station
    ends = [name for name in named[1:] if name and not A_LINE.search(name)]
    if not ends:
        about_last = query.follow_up and old and old.origin and query.mode in ("any", old.mode)
        return query.model_copy(update={"intent": old.intent}) if about_last else None
    if len(ends) == 1:
        if query.mode in ("any", "metro") and stations.find(ends[0], "metro"):
            return None
        query = query.model_copy(update={"origin": ends[0], "destination": None})
    return query.model_copy(update={"intent": "next_arrival"})


async def _service(query: Query, stations: Stations, now: datetime) -> str:
    """Whether a metro line or station is closed or late, or all of them."""
    language = query.language
    if query.mode in ("train", "bus"):
        return say("ask_trip", language)
    found = await alerts.now(now)
    names = [name for name in (query.origin, query.destination) if name]
    lines = lines_in(query.route, only_a_number=True)
    lines = lines or next((some for name in names if (some := lines_in(name))), ())
    title = render.line_names(lines, language)
    place = stations.find(names[0], "metro") if names and not lines else None
    if place:
        title = stations.name(place.stops[0], language)
        lines = tuple(line for stop in place.stops for line in metro.lines_at(stop))
        found = found and [
            a
            for a in found
            if set(a.stops) & set(place.stops) or (not a.stops and set(a.lines) & set(lines))
        ]
    elif lines:
        found = found and [a for a in found if set(a.lines) & set(lines)]
    if found:
        found.sort(key=lambda a: (a.starts(now) or now, a.kind == "normal"))
        shown = [render.alert(a, now, language, stations, True) for a in found[:SHOWN_ALERTS]]
        reply = "\n\n".join(shown)
    else:
        reply = render.no_alerts(title, lines, found is None, language)
    more = [say("ask_trip", language)] if query.mode == "any" and not (lines or place) else []
    return "\n\n".join([reply, *more])


async def _add_notices(session: Session, trains: list[Ride] | list[Departure], now: datetime):
    """What they should know about the metro lines we are showing."""
    if any(train.stop.startswith("metro:") for train in trains):
        current = await alerts.now(now) or []
        session.notices += [a for a in current if any(a.on_line(train) for train in trains)]


def _with_pin_names(query: Query) -> Query:
    """ "Here" is where they shared their location."""
    ends = {end: PIN for end in ("origin", "destination") if is_here(getattr(query, end))}
    return query.model_copy(update=ends)


def _unknown(text: str, name: str, language: str) -> str:
    return say("nothing_near", language) if name == PIN else say(text, language, name=name)


async def share(
    pin: Spot, language: str, stations: Stations, session: Session, now: datetime | None = None
) -> str:
    """They sent their location: the answer to what we asked, or else what is near it."""
    now = now or datetime.now(IST)
    session.share(pin, now)
    old, missing = session.question, session.missing
    fields = {"origin": None, "destination": None, "via": None, "route": None, "mode": "any"}
    query = Query(
        heard=None,
        language=language,
        intent="nearest_stop",
        time=When(type="now", value=None),
        follow_up=False,
        **fields | {"origin": PIN},
    )
    other = {"origin": "destination", "destination": "origin"}.get(missing)
    if other and getattr(old, other) != PIN:
        query = query.model_copy(
            update={
                **fields,
                missing: PIN,
                "intent": old.intent,
                "follow_up": True,
                "service": old.service,
            }
        )
    return await answer(query, stations, session, now)


def _is_bus_stop(name: str, stations: Stations) -> bool:
    try:
        return _bus_stops(name, stations) is not None
    except NoBusData:
        return False


def _access(place: Place, stop: str, stations: Stations) -> timedelta:
    """How long to allow between a landmark and the station: on foot, or by auto if it is far."""
    if not place.spot:
        return timedelta(0)
    km = stations.road_km(place.spot, stop)
    minutes = km * 12.5 if km <= WALKABLE_KM else 10 + km * 4
    return timedelta(minutes=5 * math.ceil(minutes / 5))


def _label(name: str, stations: Stations, language: str) -> str:
    return stations.pin.name(language) if name == PIN else name


def _reach(place: Place, stop: str, stations: Stations, language: str) -> render.Reach | None:
    """How they get between a landmark and the station we used for it."""
    if not place.spot:
        return None
    km = stations.road_km(place.spot, stop)
    return render.Reach(
        place.spot.name(language),
        km,
        _access(place, stop, stations),
        km <= WALKABLE_KM,
        place.spot.names is YOUR_LOCATION,
    )


def _walked(reach: render.Reach | None, between: int) -> int:
    """Minutes on foot at one end of a trip."""
    if reach and reach.on_foot:
        return between + round(reach.takes.total_seconds() / 60)
    return between


async def _too_near(
    start: datetime,
    arrive_by: bool,
    query: Query,
    stations: Stations,
    session: Session,
    now: datetime,
) -> str:
    """Two places with the same station: no train to take, but maybe a bus."""
    names = [query.origin, query.destination]
    labels = [_label(name, stations, query.language) for name in names]
    if await _by_bus(names, stations, start, now, arrive_by):
        reply = await _buses(start, arrive_by, query, stations, session, now)
        session.buttons.remove("train")
        return reply
    return say("too_near", query.language, a=labels[0], b=labels[1])


def _bus_stops(name: str, stations: Stations) -> BusStops | None:
    """Stops with this name, or those at the station if the landmark is close to it."""
    if name == PIN:
        stops = buses.near(stations.pin)
        return BusStops(stops) if stops else None
    if found := buses.find(name, stations):
        return found
    place = stations.near(name)
    if place and stations.road_km(place.spot, place.stops[0]) <= WALKABLE_KM:
        return buses.find(stations.name(place.stops[0], "en"), stations)
    return None


async def _bus_and_train(
    start: datetime, arrive_by: bool, query: Query, stations: Stations, now: datetime
) -> Mixed | None:
    """The best trip that takes a bus to a station, from one, or both."""
    if query.route or query.via or not (query.origin and query.destination):
        return None
    mode = query.mode if query.mode in ("train", "metro") else "any"
    try:
        ends = [_end(name, mode, stations) for name in (query.origin, query.destination)]
        if not all(ends):
            return None
        return await mixed.find(buses, tuple(ends), start, now, mode, stations, arrive_by)
    except (NoBusData, otp.PlannerDown):
        return None


def _end(name: str, mode: str, stations: Stations) -> End | None:
    """The stations here or a walk away. If there are none, the bus stops."""
    place = stations.find(name, mode) or stations.find(name) or stations.near(name, mode)
    if place and not place.spot:
        return End(dict.fromkeys(place.stops, 0))
    walks = {
        stop: _access(place, stop, stations) // timedelta(minutes=1)
        for stop in (place.stops if place else ())
        if stations.road_km(place.spot, stop) <= WALKABLE_KM
    }
    if walks:
        return End(walks)
    spot = place.spot if place else stations.spot(name)
    if spot and (stops := buses.near(spot) or buses.near(spot, NEAR_BUS_KM)):
        return End({}, BusStops(stops))
    named = None if name == PIN else buses.find(name, stations)
    return End({}, named) if named else None


async def _show_mixed(
    trip: Mixed,
    auto: datetime | None,
    arrive_by: bool,
    query: Query,
    stations: Stations,
    session: Session,
    now: datetime,
) -> str:
    """`auto` is when they get there, or can set off, with an auto in place of the bus."""
    session.buttons = ["later", "back", *(["auto"] if auto else [])]
    session.shown_until, session.from_door = trip.starts, True
    await _add_notices(session, list(trip.journey.rides), now)
    session.tickets = [*fares.to_buy(trip.journey.rides), "bus"]
    train = trip.journey.rides[0]
    late = delay(train, {train: trip.status}) if trip.status else timedelta(0)
    session.trains = [(trip.before, trip.starts) if trip.before else (train, trip.starts - late)]
    session.arrives = trip.ends
    session.way = Way(
        trip.starts,
        trip.ends,
        trip.journey.rides,
        trip.before,
        trip.after,
        walk_before=trip.before.walk_before if trip.before else trip.walk_before,
        walk_after=trip.after.walk_after if trip.after else trip.walk_after,
    )
    session.live = _can_follow([trip.before] if trip.before else [], query.language)
    sooner = auto and (auto - trip.starts if arrive_by else trip.ends - auto) >= WORTH_CHANGING
    titles = [
        stations.name(place.stops[0], query.language)
        if (place := stations.find(name)) and not place.spot
        else spot.name(query.language)
        if (spot := stations.spot(name))
        else name
        for name in (query.origin, query.destination)
    ]
    reply = render.mixed(
        trip, titles, auto if sooner else None, now, stations, query.language, arrive_by
    )
    if query.mode == "bus":
        reply = f"{say('no_direct_short', query.language)}\n\n{reply}"
    return reply + _way_back_note(session, now, query.language)


async def _buses(
    start: datetime,
    arrive_by: bool,
    query: Query,
    stations: Stations,
    session: Session,
    now: datetime,
    direct_only: bool = False,
) -> str:
    """Direct buses. Without one, or if it is much slower, a bus and a train.

    `direct_only` means the two were already compared."""
    trip = None
    if not direct_only:
        trip = await _bus_and_train(start, arrive_by, query, stations, now)
    asked, language, places, titles = start, query.language, [], []
    try:
        for which in ("origin", "destination"):
            name = getattr(query, which)
            if not name:
                continue
            place = _bus_stops(name, stations)
            if not place and trip:
                return await _show_mixed(trip, None, arrive_by, query, stations, session, now)
            if not place:
                session.ask_for(which)
                return _unknown("unknown_stop", name, language)
            places.append(place)
            titles.append(
                stations.name(place.station, language)
                if place.station
                else _label(name, stations, language)
            )
        if len(places) == 2 and places[0].stops.keys() == places[1].stops.keys():
            session.ask_for("destination")
            return say("same", language)
        until = start if arrive_by else None
        if until:
            start = max(now, until - BUS_WINDOW)
        destination = places[1] if len(places) == 2 else None
        found = await buses.next(places[0], destination, query.route, start, now, until)
        if query.origin == PIN:
            found = [bus for bus in found if _can_walk_to(bus, start)]
    except NoBusData:
        return say("no_bus", language)
    reachable = (
        place.station or stations.near(name)
        for place, name in zip(places, (query.origin, query.destination), strict=False)
    )
    by_train = ["train"] if destination and all(reachable) else []
    slower = query.mode == "any" and not _as_good(found, trip, asked, arrive_by)
    if trip and (not found or slower):
        reply = await _show_mixed(trip, None, arrive_by, query, stations, session, now)
        session.buttons += ["bus"] if found else []
        return reply
    if not found:
        session.buttons = by_train
        return say("no_direct_bus" if destination else "no_buses", language)
    session.buttons = ["later", *(["back"] if destination else []), *by_train]
    shown = found[-SHOWN_BUSES:] if arrive_by else found[:SHOWN_BUSES]
    session.shown_until = shown[-1].departs
    session.trains = [(bus, bus.departs - timedelta(minutes=bus.walk_before)) for bus in shown]
    session.arrives, session.tickets = shown[0].arrives, ["bus"]
    if not any(bus.live for bus in shown) and not arrive_by:
        shown += [bus for bus in found if bus.live][:1]  # the one we are surest of
    session.live = _can_follow(shown, language)
    if destination:
        first = min(shown, key=lambda bus: bus.arrives + timedelta(minutes=bus.walk_after))
        leaves_at = first.departs - timedelta(minutes=first.walk_before)
        gets_in = first.arrives + timedelta(minutes=first.walk_after)
        walks = {"walk_before": first.walk_before, "walk_after": first.walk_after}
        session.way = Way(leaves_at, gets_in, before=first, **walks)
    walk = query.origin == PIN
    return render.buses(titles, shown, now, language, walk) + _way_back_note(session, now, language)


def _as_good(found: list[Bus], trip: Mixed | None, start: datetime, arrive_by: bool) -> bool:
    """Whether a direct bus is about as good as a trip with a change, or better."""
    if not trip or not found:
        return bool(found)
    if arrive_by:
        return max(bus.departs for bus in found) >= trip.starts - WORTH_CHANGING
    return quickest_bus(found, start, trip.ends + WORTH_CHANGING) is not None


def _can_walk_to(bus: Bus, start: datetime) -> bool:
    return bus.departs - timedelta(minutes=bus.walk_before) >= start.replace(second=0)


def _way_back_note(session: Session, now: datetime, language: str) -> str:
    if not session.not_before or session.not_before <= now:
        return ""
    return "\n\n" + say("way_back", language, t=bold(render.clock(session.not_before, language)))


async def _board(
    place: Place,
    start: datetime,
    language: str,
    stations: Stations,
    session: Session,
    now: datetime,
) -> str:
    found, statuses, session.notices = await _departures(place.stops, start, stations, now)
    cancelled = [d for d in found if _cancelled(d, statuses) and d.departs >= start]
    found = [d for d in found if can_catch(d, statuses, start)]
    if not found:
        return say("no_route", language)
    found = sorted(found, key=lambda d: leaves(d, statuses))[:SHOWN_ON_BOARD]
    session.shown_until = leaves(found[-1], statuses)
    session.buttons = ["later"]
    await _add_notices(session, found, now)
    to_station = _access(place, place.stops[0], stations)
    session.trains = [(d, d.departs - to_station) for d in found]
    reach = _reach(place, place.stops[0], stations, language)
    station = stations.name(place.stops[0], language)
    note = render.access(reach, station, language) if reach else ""
    found.sort(key=lambda d: d.departs)  # late ones too, or the times would look mixed up
    cancelled = [d for d in cancelled if d.departs <= found[-1].departs]
    return render.board(station, found, statuses, cancelled, now, stations, language, note)


async def _departures(
    stops: tuple[str, ...], start: datetime, stations: Stations, now: datetime
) -> tuple[list[Departure], Statuses, list[Alert]]:
    """What leaves from here, and the notices about what doesn't."""
    # Trains that are late may still be on their way, so look back a little too
    late, later, current = await asyncio.gather(
        otp.departures(stops, start - LOOK_BACK, 20),
        otp.departures(stops, start, 12),
        alerts.now(now),
    )
    later += metro.departures(stops, start)
    names = {stations.name(stop, "en") for stop in stops}
    found = [d for d in dict.fromkeys(late + later) if d.towards not in names]  # not ending here
    closed = {a: None for a in current or [] if any(a.shuts(d, stations) for d in found)}
    found = [d for d in found if not any(a.shuts(d, stations) for a in closed)]
    return found, await railradar.statuses(found, now), list(closed)


def _spot(name: str, stations: Stations) -> Spot | None:
    """Where a station, a landmark or their pin is."""
    if place := stations.find(name):
        lat, lon = stations.where[place.stops[0]]
        return Spot(stations.names[place.stops[0]], lat, lon, 3)
    return stations.spot(name)


def _services(query: Query, stations: Stations, session: Session, now: datetime) -> str:
    """Hospitals, police stations and so on. The last trip stays the one follow-ups are about."""
    language, old = query.language, session.question
    name = query.origin or query.destination or (PIN if session.is_near_pin(now) else None)
    known = query.follow_up and session.pin and old and PIN in (old.origin, old.destination)
    if name == PIN and not (session.is_near_pin(now) or known):
        name = None
    spot = (
        _spot(name, stations.with_pin(session.pin) if session.pin else stations) if name else None
    )
    if not spot:
        session.start(query, now)
        session.ask_for("origin")
        # They may not have time to look for the pin button
        help_now = say("emergency", language)
        text = say("unknown", language, name=name) if name else say("share", language)
        return f"{help_now}\n\n{text}"
    if old and old.service:
        session.start(query.model_copy(update={"origin": name, "service": None}), now)
    kinds = IN_ALL_SERVICES if query.service == "all" else (query.service,)
    found = {
        kind: services.near(spot, kind, SHOWN_IN_ALL.get(kind, 1) if len(kinds) > 1 else 3)
        for kind in kinds
    }
    found = {kind: [(km * ROAD, one) for km, one in some] for kind, some in found.items()}
    session.places = [
        (render.service_label(km, one, language), f"{kind}:{one.spot.lat},{one.spot.lon}")
        for kind, some in found.items()
        for km, one in some
    ]
    title = None if spot.names is YOUR_LOCATION else spot.name(language)
    return render.services_near(title, list(found), bool(session.places), language)


@dataclass(frozen=True)
class OnMap:
    """A place to show on a map in the chat."""

    title: str
    kind: str
    lat: float
    lon: float


def on_map(code: str, language: str, stations: Stations) -> OnMap | None:
    """The place a button stands for. It needs no session, so old buttons still work."""
    kind, _, where = code.partition(":")
    if kind == "stop":
        feed = where.partition(":")[0]
        if feed in FEEDS and where in stations.where:
            name = stations.name(where, language)
            return OnMap(name, say(f"kind_{FEEDS[feed]}", language), *stations.where[where])
        try:
            found = buses.place(where.removeprefix("bus:")) if feed == "bus" else None
        except NoBusData:
            return None
        if not found:
            return None
        return OnMap(render.bus_stop(found[0]), say("kind_bus", language), *found[1:])
    try:
        lat, lon = map(float, where.split(","))
    except ValueError:
        return None
    found = services.at(kind, lat, lon)
    return (
        OnMap(render.service_name(found, language), say(kind, language), lat, lon)
        if found
        else None
    )


async def _nearby(
    name: str | None, query: Query, stations: Stations, session: Session, now: datetime
) -> str:
    """The nearest stations and bus stops, with what leaves from them next."""
    language = query.language
    if not name:
        session.ask_for("origin")
        return say("share", language)
    spot = _spot(name, stations)
    if not spot:
        session.ask_for("origin")
        return say("unknown", language, name=name)

    async def station(stop: str) -> render.Nearby:
        """One station, with both halves of it if they share a name, as at Dadar."""
        title, kind = stations.name(stop, "en"), FEEDS[stop.split(":")[0]]
        same = stations.find(title, kind)
        stops = [s for s in same.stops if stations.km(spot, s) < stations.km(spot, stop) + 0.5]
        km, takes = stations.road_km(spot, stop), _access(Place((stop,), spot), stop, stations)
        near = render.Nearby(
            stations.name(stop, language), km, takes, km <= WALKABLE_KM, [], kind, stop=stop
        )
        try:
            found, status, closed = await _departures(tuple(stops), now + takes, stations, now)
        except otp.PlannerDown:
            near.down = True
            return near
        statuses.update(status)
        session.notices += closed
        found = [d for d in found if can_catch(d, status, now + takes)]
        found.sort(key=lambda d: leaves(d, status))
        near.found = _varied(found, lambda d: (d.line, d.towards), SHOWN_NEARBY)
        near.found.sort(key=lambda d: d.departs)
        await _add_notices(session, near.found, now)
        return near

    async def bus_stops() -> list[render.Nearby]:
        """The nearest with a bus coming, and then only those with other buses."""
        near, seen, wanted = [], set(), NEAR_BUS_STOPS if query.mode == "bus" else 1
        try:
            for title, stops in list(buses.by_name(buses.near(spot)).items())[:TRIED_BUS_STOPS]:
                found = await buses.next(stops, None, None, now, now)
                new = [bus for bus in found if (bus.route, bus.towards) not in seen]
                seen |= {(bus.route, bus.towards) for bus in found}
                if stop := bus_stop(title, stops, new):
                    near.append(stop)
                if len(near) == wanted:
                    break
        except NoBusData:
            return []
        return near

    def bus_stop(title: str, stops: BusStops, found: list[Bus]) -> render.Nearby | None:
        found = [bus for bus in found if _can_walk_to(bus, now)]
        if not found:
            return None
        away = min(stops.stops.values())
        return render.Nearby(
            title,
            away * ROAD,
            timedelta(minutes=max(1, round(away * WALK_MINUTES))),
            True,
            _varied(found, lambda bus: (bus.route, bus.towards), SHOWN_NEARBY_BUSES),
            stop=f"bus:{min(stops.stops, key=stops.stops.get)}",
        )

    statuses: Statuses = {}
    around = [station(stop) for stop in _nearest_stations(spot, query.mode, stations)]
    buses_too = [bus_stops()] if query.mode in ("any", "bus") else []
    found = await asyncio.gather(*around, *buses_too)
    if buses_too:
        found = [*found[:-1], *found[-1]]
    if not found:
        session.ask_for("origin")
        return say("nothing_near", language)
    # What they send next is where they want to go from here
    onward = {"origin": name, "destination": None, "intent": "plan_trip", "mode": "any"}
    session.start(query.model_copy(update=onward), now)
    session.ask_for("destination")
    session.buttons = ["services"]
    session.places = [(render.stop_label(near), f"stop:{near.stop}") for near in found]
    title = None if spot.names is YOUR_LOCATION else spot.name(language)
    return render.nearby(title, list(found), statuses, now, stations, language)


def _without_repeats(found: list[Journey], start: datetime, arrive_by: bool) -> list[Journey]:
    """For a metro that runs every few minutes, the planner offers a trip for every minute."""
    kept = {}
    for journey in found:
        rides = tuple(replace(ride, every=metro.every(ride)) for ride in journey.rides)
        journey = replace(journey, rides=rides)
        if rides[0].every and not arrive_by and rides[0].departs < start.replace(second=0):
            continue
        fixed = tuple(ride for ride in rides if not ride.every)
        key = (render.way(journey), fixed) if rides[0].every else rides
        kept.setdefault(key, journey)
    return list(kept.values())


def _nearest_stations(spot: Spot, mode: str, stations: Stations) -> list[str]:
    """The nearest train and the nearest metro station. One far away only if it is all there is,
    or what they asked for."""
    near = []
    for feed, kind in FEEDS.items():
        if mode in ("any", kind):
            away, stop = stations.nearest(spot, feed)[0]
            near.append((away, stop))
    near.sort()
    furthest = FARTHEST_KM if mode == "any" else ASKED_KM
    return [
        stop for n, (away, stop) in enumerate(near) if away <= (furthest if n == 0 else NEARBY_KM)
    ]


def _varied(found: list, kind: Callable, count: int) -> list:
    """The first of each kind, so that five trains one way don't hide those the other way."""
    firsts = {}
    for leaving in found:
        firsts.setdefault(kind(leaving), leaving)
    return list(firsts.values())[:count]


async def _by_bus(
    names: list[str], stations: Stations, start: datetime, now: datetime, arrive_by: bool
) -> list[Bus] | None:
    """Direct buses for a trip we are answering by train and metro. None if we can't tell."""
    until = start if arrive_by else None
    try:
        places = [_bus_stops(name, stations) for name in names]
        if not all(places):
            return []
        start = max(now, start - BUS_WINDOW) if arrive_by else start
        return await buses.next(*places, None, start, now, until)
    except NoBusData:
        return None


def quickest_bus(found: list[Bus], start: datetime, before: datetime) -> Bus | None:
    """A bus that gets there sooner. A live one if we can, as the others may never come."""

    def gets_in(bus: Bus) -> datetime:
        return bus.arrives + timedelta(minutes=bus.walk_after)

    options = [bus for bus in found if _can_walk_to(bus, start) and gets_in(bus) < before]
    return min(options, key=lambda bus: (not bus.live, gets_in(bus)), default=None)


async def _trip(
    origin: Place,
    destination: Place,
    via: Place | None,
    mode: str,
    asked_for: datetime,
    start: datetime,
    arrive_by: bool,
    query: Query,
    stations: Stations,
    session: Session,
    now: datetime,
) -> str:
    """`asked_for` is when they set out, and `start` when they can be at the station."""
    language = query.language
    by_rail, session.by_rail = session.by_rail, False
    by_auto, session.by_auto = session.by_auto, False
    landmark = bool(origin.spot or destination.spot)
    if arrive_by:
        start -= _access(destination, destination.stops[0], stations)

    async def search(**through) -> list[Journey]:
        ends = origin.stops, destination.stops
        known = {"stations": stations, "now": now}
        searches = [alerts.journeys(*ends, start, mode, arrive_by, **known, **through)]
        through = {**through, "count": 12}
        if not arrive_by and mode != "metro" and not session.best_only:
            # Trains that are late may still be on their way, so look back a little too
            searches.append(alerts.journeys(*ends, start - LOOK_BACK, mode, **known, **through))
        results = await asyncio.gather(*searches)
        session.notices += [alert for _, closed in results for alert in closed]
        trips = _without_repeats([j for some, _ in results for j in some], start, arrive_by)
        if landmark:
            return [j for j in trips if in_time(j)]
        return [j for j in trips if not _starts_elsewhere(j, origin)] or trips

    def onward(journey: Journey) -> timedelta:
        return _access(destination, journey.destination, stations)

    def in_time(journey: Journey) -> bool:
        """With the time between the landmark and the station this trip uses."""
        # From a landmark they go straight to the station where the train is
        if origin.spot and journey.walk_before >= render.SHORT_WALK:
            return False
        if destination.spot and journey.walk_after >= render.SHORT_WALK:
            return False
        if arrive_by:
            return journey.ends + onward(journey) <= asked_for
        # The train may be late, so this allows what we look back for
        ready = start + _access(origin, journey.origin, stations)
        ready -= _access(origin, origin.stops[0], stations)
        return journey.rides[0].departs >= ready - LOOK_BACK

    async def by_bus_too() -> Mixed | None:
        if not landmark or by_auto or via:
            return None
        return await _bus_and_train(asked_for, arrive_by, query, stations, now)

    async def search_via() -> list[Journey]:
        if not via:
            return []
        fixed = tuple(stop for stop in via.stops if not metro.has_gaps(stop))
        return await search(via=fixed or via.stops, get_off=not fixed, count=VIA_COUNT)

    found, through, trip = await asyncio.gather(search(), search_via(), by_bus_too())
    statuses = await railradar.statuses(
        list(dict.fromkeys(j.rides[0] for j in [*found, *through])), now
    )
    through = [_with_later_change(j, through, statuses) for j in through]
    if via:
        found = _without_repeats([*found, *through], start, arrive_by)
    found = [_with_later_change(j, found, statuses) for j in found]
    direct_only = query.intent == "next_arrival" and not via
    earliest = start
    if arrive_by:
        earliest = now + _access(origin, origin.stops[0], stations)
    chosen = choose(found, statuses, earliest, direct_only, arrive_by, onward)
    if landmark and chosen:
        # The way to the station is part of the answer, so every option must use the same one
        ends = _station_names(chosen[0], stations)
        same = [j for j in found if _station_names(j, stations) == ends]
        chosen = choose(same, statuses, earliest, direct_only, arrive_by, onward)
    names = [query.origin, query.destination]
    if chosen:
        # "Airport" is two terminals: compare with buses to the one this trip goes to
        names = [
            name if place.spot and _is_bus_stop(name, stations) else stations.name(stop, "en")
            for name, place, stop in zip(
                names,
                (origin, destination),
                (chosen[0].origin, chosen[0].destination),
                strict=True,
            )
        ]
    buses_found = await _by_bus(names, stations, asked_for, now, arrive_by)
    session.buttons = ["bus"] if buses_found else []
    direct = query.mode == "any" and not (by_rail or by_auto or via)
    if landmark and buses_found and direct:
        # A bus that goes to the place itself can beat a train to the nearest station
        there = None
        if chosen and not arrive_by:
            there = arrives(chosen[0], statuses) + _access(
                destination, chosen[0].destination, stations
            )
        beats_train = there and quickest_bus(buses_found, asked_for, there)
        beats_both = trip and _as_good(buses_found, trip, asked_for, arrive_by)
        if beats_train or beats_both or not (chosen or trip):
            return await _buses(
                asked_for, arrive_by, query, stations, session, now, direct_only=True
            )
    if trip:
        auto, worse = None, timedelta(0)
        if chosen:
            train = chosen[0]
            if arrive_by:
                auto = train.rides[0].departs - _access(origin, train.origin, stations)
                worse = auto - trip.starts
            else:
                auto = arrives(train, statuses) + onward(train)
                worse = trip.ends - auto
        if worse < MUCH_LATER:
            reply = await _show_mixed(trip, auto, arrive_by, query, stations, session, now)
            session.buttons += ["bus"] if buses_found else []
            return reply
    if not chosen:
        return say("no_route", language)
    await _add_notices(session, [ride for j in chosen for ride in j.rides], now)
    ends = ((origin, chosen[0].origin), (destination, chosen[0].destination))
    reach = tuple(_reach(place, stop, stations, language) for place, stop in ends)
    autos = [side.takes if side and not side.on_foot else None for side in reach]
    session.way = Way(
        _set_off(chosen[0]) - _access(origin, chosen[0].origin, stations),
        arrives(chosen[0], statuses) + onward(chosen[0]),
        chosen[0].rides,
        auto_before=autos[0],
        auto_after=autos[1],
        walk_before=_walked(reach[0], chosen[0].walk_before),
        walk_after=_walked(reach[1], chosen[0].walk_after),
    )

    quicker = faster(found, chosen, statuses, start) if direct_only and not arrive_by else None
    note, via_name, seen = "", None, [chosen]
    if via:
        name = stations.name(via.stops[0], language)
        # If the trains that way are late, one that misses its change is no way to go
        through = [j for j in through if not render.misses_change(j, statuses)]
        asked = choose(through, statuses, earliest, False, arrive_by, onward)
        if not asked:
            note = say("no_via", language, x=name)
        elif chosen[0] in through or _same_way(chosen[0], asked[0]):
            note = say("via_best", language, x=name)
        else:
            # The best way, and the best through that place, each with its later times
            sides = [[j for j in side if _same_way(j, side[0])] for side in (chosen, asked)]
            chosen, via_name = sides[0] + sides[1], name
            seen = sides
    session.buttons = ["later", "back", *session.buttons]
    shown = [*chosen, quicker] if quicker else chosen
    session.tickets = list(dict.fromkeys(t for j in shown for t in fares.to_buy(j.rides)))
    # Those we show first, then the rest, because they may ask for one of them by its time
    known = [j for j in found if j.rides[0] not in statuses or not statuses[j.rides[0]].gone]
    session.trains = [
        (j.rides[0], _set_off(j) - _access(origin, j.origin, stations))
        for j in [*chosen, *known]
        if not _cancelled(j.rides[0], statuses)
    ]
    # "Later" goes on from the way whose last train is sooner, so neither way has a gap
    session.shown_until = min(max(leaves(j.rides[0], statuses) for j in side) for side in seen)
    # Either may be the one they take
    either = {chosen[0], *(asked[:1] if via_name else [])}
    session.arrives = max(arrives(j, statuses) + onward(j) for j in either)
    last = max(j.rides[0].departs for j in chosen)
    cancelled = [
        j.rides[0]
        for j in found
        if _cancelled(j.rides[0], statuses) and now <= j.rides[0].departs <= last
    ]
    compare = query.mode == "any" and not (direct_only or arrive_by or landmark)
    reply = render.journeys(
        chosen,
        quicker,
        statuses,
        list(dict.fromkeys(cancelled)),
        now,
        stations,
        language,
        arrive_by,
        compare and buses_found is not None,
        quickest_bus(buses_found or [], start, arrives(chosen[0], statuses)) if compare else None,
        via_name,
        reach,
    )
    reply += _way_back_note(session, now, language)
    return f"{note}\n\n{reply}" if note else reply


def _starts_elsewhere(journey: Journey, origin: Place) -> bool:
    """ "CSMT" is a train and a metro station. A walk from one to the other, to board there, is no
    trip of its own: they may as well be there already."""
    boards = station_id(journey.rides[0].stop)
    return (
        journey.walk_before >= render.SHORT_WALK
        and boards != journey.origin
        and boards in origin.stops
    )


def _with_later_change(journey: Journey, found: list[Journey], statuses: Statuses) -> Journey:
    """If its first train is too late for the next one, the same trip with a later second train."""
    if not render.misses_change(journey, statuses):
        return journey
    first, second = journey.rides[:2]
    options = [
        replace(
            journey,
            rides=(first, *other.rides[1:]),
            ends=other.ends,
            walks=other.walks,
            walk_after=other.walk_after,
        )
        for other in found
        if len(other.rides) > 1
        and other.destination == journey.destination
        and other.rides[0].destination == first.destination
        and other.rides[1].origin == second.origin
    ]
    options = [j for j in options if not render.misses_change(j, statuses)]
    return min(options, key=lambda j: j.ends, default=journey)


def _station_names(journey: Journey, stations: Stations) -> list[str]:
    return [stations.name(stop, "en") for stop in (journey.origin, journey.destination)]


def _same_way(a: Journey, b: Journey) -> bool:
    return render.way(a) == render.way(b)


def start_time(time: When, now: datetime) -> datetime:
    """The time asked for, on the day they named. Without one: today or, if that has passed,
    tomorrow."""
    try:
        asked = datetime.strptime(time.value, "%H:%M") if time.value else None
    except ValueError:
        asked = None
    if time.type == "now":
        asked = None
    if time.day in (None, "today"):
        if not asked:
            return now
        when = now.replace(hour=asked.hour, minute=asked.minute, second=0, microsecond=0)
        return when if when >= now or time.day else when + timedelta(days=1)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    ahead = 1 if time.day == "tomorrow" else (WEEK.index(time.day) - now.weekday()) % 7
    since = timedelta(
        hours=asked.hour if asked else DAY_STARTS, minutes=asked.minute if asked else 0
    )
    when = midnight + timedelta(days=ahead) + since
    if when >= now:
        return when
    return when + timedelta(days=7) if asked else now  # "on Sunday", said on a Sunday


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


def _set_off(journey: Journey) -> datetime:
    """By the timetable, even if it is late now: a reminder must not come after it has left."""
    walk = journey.walk_before if journey.walk_before >= render.SHORT_WALK else 0
    return journey.rides[0].departs - timedelta(minutes=walk)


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
    onward: Callable[[Journey], timedelta] = lambda journey: timedelta(0),
) -> list[Journey]:
    """The few worth showing, best first: soonest to arrive, or last to leave. Allows for delays.

    `onward` is the time from the station to the place they are going.
    """
    found = [j for j in found if can_make(j, statuses, start)]
    # A late first train can miss the next one: show those only if there is nothing better
    found = [j for j in found if not render.misses_change(j, statuses)] or found
    direct = [j for j in found if len(j.rides) == 1]
    if direct_only and direct:
        found = direct
    if arrive_by:
        return _few_ways(sorted(found, key=lambda j: j.rides[0].departs, reverse=True))

    kept: list[Journey] = []
    for journey in sorted(found, key=lambda j: (arrives(j, statuses) + onward(j), len(j.rides))):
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
