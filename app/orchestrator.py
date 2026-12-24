"""Answer one understood question. Every channel uses this."""

from datetime import datetime, timedelta

from app.replies import render
from app.replies.render import say
from app.stops.resolver import Place, Stations
from app.transit import otp
from app.transit.otp import IST, Journey
from app.understanding.schema import Query, When

SHOWN = 3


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
            names = {stations.name(stop, "en") for stop in places[0].stops}
            # Leave out trains that end here
            found = [d for d in await otp.departures(places[0].stops, 12) if d.towards not in names]
            if not found:
                return say("no_route", language)
            station = stations.name(places[0].stops[0], language)
            return render.board(station, found[:6], now, stations, language)

        origin, destination = places
        if set(origin.stops) & set(destination.stops):
            return say("same", language)
        arrive_by = query.time.type == "arrive_by" and query.time.value is not None
        found = await otp.journeys(
            origin.stops, destination.stops, start_time(query.time, now), mode, arrive_by
        )
    except otp.PlannerDown:
        return say("down", language)
    chosen = choose(found, now, direct_only=query.intent == "next_arrival", arrive_by=arrive_by)
    if not chosen:
        return say("no_route", language)
    return render.journeys(chosen, now, stations, language)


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


def choose(
    found: list[Journey], now: datetime, direct_only: bool, arrive_by: bool
) -> list[Journey]:
    """The few worth showing. `found` is best first."""
    found = [j for j in found if j.rides[0].departs >= now]
    direct = [j for j in found if len(j.rides) == 1]
    if direct_only and direct:
        found = direct
    if arrive_by:
        return sorted(found[:SHOWN], key=lambda j: j.rides[0].departs)
    kept: list[Journey] = []
    for journey in found:
        # Leaving earlier but arriving later than one we already show helps nobody
        if all(journey.rides[0].departs > k.rides[0].departs for k in kept):
            kept.append(journey)
    return kept[:SHOWN]
