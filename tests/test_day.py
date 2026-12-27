"""A day out with several places, and the days of the week."""

import asyncio
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from test_buses import NOW, data, said  # noqa: F401, `data` is a fixture

from app import orchestrator
from app.channels.telegram import with_buttons
from app.orchestrator import one_leg, start_time
from app.replies.markup import plain
from app.replies.render import TEXT, say
from app.sessions.store import Session
from app.stops.landmarks import Spot, pin
from app.stops.resolver import Stations
from app.transit.buses import Bus, Buses
from app.transit.day import Stop, Way, best_order, better, by_road
from app.transit.otp import IST
from app.understanding.backups import _without
from app.understanding.check import not_said
from app.understanding.schema import Query, When

# From Kurla going north: the office is a walk away, Juhu 6 km and Versova 22 km


NOWHERE = Path("no-such-file.csv")  # the real landmarks are far from these stations


def day(*stops, origin="Kurla", destination=None, **changes) -> Query:
    visits = [
        {"place": s} if isinstance(s, str) else {"place": s[0], "minutes": s[1]} for s in stops
    ]
    return said(origin, destination, "any", **{"intent": "itinerary", "stops": visits, **changes})


@pytest.fixture
def plan(data, monkeypatch):  # noqa: F811
    """Every ride takes 30 minutes, unless `rides` is False: then there are none."""
    session = Session(chat=1)
    monkeypatch.setattr(orchestrator, "buses", Buses(data / "buses.sqlite"))
    whole = orchestrator._answer

    def ask(query: Query, rides=True, now=NOW) -> str:
        ask.trips = []

        async def answer(trip, stations, asked, now):
            if trip.intent != "plan_trip":
                return await whole(trip, stations, asked, now)
            when = start_time(trip.time, now)
            ask.trips.append((trip.origin, trip.destination, f"{when:%d %H:%M}"))
            ends = when + timedelta(minutes=30)
            bus = Bus("9", trip.destination, trip.origin, trip.destination, when, ends, False)
            asked.way = Way(when, ends, before=bus) if rides else None
            return ""

        monkeypatch.setattr(orchestrator, "_answer", answer)
        return plain(asyncio.run(orchestrator.answer(query, Stations(data, NOWHERE), session, now)))

    ask.session = session
    return ask


def test_the_shortest_order_and_a_stay_at_each_place(plan):
    text = plan(day("Versova", ("Juhu Beach", 90)))
    assert plan.trips == [
        ("Kurla", "Juhu Beach", "24 14:00"),
        ("Juhu Beach", "Versova", "24 16:00"),
    ]
    assert "Your plan: 2 places" in text
    assert "1. Juhu Beach" in text and "2. Versova" in text
    assert "Start 2:00 PM, finish at about 5:30 PM" in text.replace(",\n", ", ")
    assert "stay 1 h 30 min" in text and "stay 1 hour" in text
    assert plain(say("plan_order", "en")) in text
    assert "“2 hours at Versova”" in text  # the one without a time


def test_their_own_order_and_the_way_home(plan):
    text = plan(day("Versova", "Juhu Beach", destination="Kurla", in_order=True))
    assert [trip[1] for trip in plan.trips] == ["Versova", "Juhu Beach", "Kurla"]
    assert plain(say("plan_order", "en")) not in text
    assert "Your plan: 2 places" in text  # home is not one of them
    assert "stay" not in text.split("3. Kurla")[1].split("Where you gave")[0]


def test_a_short_way_is_walked_and_without_rides_there_is_an_auto(plan):
    text = plan(day("Income Tax Office", "Versova"), rides=False)
    assert plan.trips == [("Income Tax Office", "Versova", "24 15:20")]
    assert "🚶 Walk about 20 min" in text and "🛺 Auto or taxi, about" in text


def test_buttons_hold_all_they_need(plan, data):  # noqa: F811
    plan(day("Income Tax Office", "Versova"))
    _, buttons = with_buttons("", plan.session)
    (first, walk), (second, ride) = buttons
    assert (first, second) == ("🧭 1. Income Tax Office (BKC)", "🧭 2. Versova")
    assert walk.startswith("https://www.google.com/maps/dir/") and "travelmode=walking" in walk
    assert ride.startswith("leg:en:") and len(ride.encode()) <= 64

    code, later = ride.removeprefix("leg:en:"), NOW - timedelta(hours=1)
    asyncio.run(one_leg(code, "en", Stations(data, NOWHERE), Session(), later))
    assert plan.trips[-1] == ("Income Tax Office (Bkc)", "Versova", "24 15:20")
    # Later that day, it is about leaving now
    asyncio.run(one_leg(code, "en", Stations(data, NOWHERE), Session(), NOW + timedelta(hours=5)))
    assert plan.trips[-1][2] == "24 19:00"


def test_from_where_they_are(plan, data):  # noqa: F811
    plan.session.share(pin(19.0003, 72.8803), NOW)
    text = plan(day("Versova", origin=None))
    assert "From Your location" in text
    code = with_buttons("", plan.session)[1][0][1].removeprefix("leg:en:")
    mine = Session()
    asyncio.run(one_leg(code, "en", Stations(data, NOWHERE), mine, NOW))
    assert plan.trips[-1][:2] == ("my location", "Versova") and mine.pin


@pytest.mark.parametrize("code", ["", "x", "1,2;3,4@", "1,2;3,4@zz", "1,2@z", "9;9@9", "a,b;c,d@1"])
def test_strange_buttons_do_nothing(plan, data, code):  # noqa: F811
    assert asyncio.run(one_leg(code, "en", Stations(data, NOWHERE), Session(), NOW)) is None


def test_changing_the_plan(plan):
    plan(day("Versova", "Juhu Beach"))
    text = plan(day(("Juhu Beach", 120), origin=None, follow_up=True))
    assert "stay 2 h" in text and "2. Versova" in text
    text = plan(day("Income Tax Office", origin=None, follow_up=True))
    assert "Your plan: 3 places" in text
    text = plan(day(("Versova", 0), origin=None, follow_up=True))
    assert "Your plan: 2 places" in text and "Versova" not in text


def test_what_is_missing_is_asked_for(plan):
    assert plan(day(origin="Kurla")) == plain(say("ask_stops", "en", n=6))
    assert plan(day("Versova", origin=None, follow_up=True)) and "1. Versova" in plan(
        day(origin=None, follow_up=True)
    )
    plan.session.clear()
    assert plan(day("Versova", origin=None)) == plain(say("ask_origin", "en"))
    # They may answer with only the name of a place
    assert "1. Versova" in plan(said("Kurla", intent="plan_trip", mode="any", follow_up=True))


def test_places_we_can_not_plan_are_named(plan):
    text = plan(day("Versova", "Xyzzyville"))
    assert "I couldn't find: Xyzzyville." in text and "1. Versova" in text
    assert "I couldn't find: Xyzzyville." in plan(day("Xyzzyville"))


def test_an_island_is_not_reached_by_auto(data):  # noqa: F811
    stations = Stations(data, NOWHERE)
    assert not orchestrator._served(Spot({"en": "Elephanta Caves"}, 19.0, 72.88, 3), stations)
    assert not orchestrator._served(Spot({"en": "At sea"}, 18.5, 72.5, 3), stations)
    assert orchestrator._served(Spot({"en": "Here"}, 19.01, 72.88, 3), stations)


def test_too_many_places(plan):
    names = [
        "Versova",
        "Juhu Beach",
        "Income Tax Office",
        "Kurla",
        "Versova",
        "Juhu Beach",
        "Versova",
    ]
    assert "I can plan 6 places at a time" in plan(day(*names))


def test_done_by_a_time(plan):
    late = plain(say("plan_late", "en", t="3:00 PM"))
    assert late in plan(day("Versova", time={"type": "arrive_by", "value": "15:00"}))
    assert "This plan ends after" not in plan(
        day("Versova", time={"type": "arrive_by", "value": "20:00"})
    )


@pytest.mark.parametrize("language", TEXT)
def test_every_language(plan, language):
    time = {"type": "depart_at", "value": "10:00", "day": "tomorrow"}
    text = plan(day("Versova", "Juhu Beach", language=language, time=time))
    assert say("tomorrow", language) in text and "10:00" in text
    assert "{" not in text


def test_a_long_ride_is_kept_and_a_much_slower_short_one_is_not():
    a, near, far = (Spot({"en": "x"}, 19 + d, 72.88, 1) for d in (0, 0.03, 0.2))
    slow = Way(NOW, NOW + timedelta(minutes=70))
    assert better(slow, by_road(a, near, NOW), 4.3, NOW).by_auto
    assert better(slow, by_road(a, far, NOW), 29, NOW) is slow
    tomorrow = Way(NOW + timedelta(hours=9), NOW + timedelta(hours=10))
    assert better(tomorrow, by_road(a, far, NOW), 29, NOW).by_auto


def test_the_order_ends_near_home():
    def stop(name: str, lat: float) -> Stop:
        return Stop(name, Spot({"en": name}, lat, 72.88, 1))

    a, b = stop("a", 19.1), stop("b", 19.2)
    assert best_order(stop("home", 19.0), [b, a], None) == [a, b]
    assert best_order(stop("home", 19.3), [a, b], stop("friend", 19.0)) == [b, a]


@pytest.mark.parametrize(
    "named, value, expected",
    [  # NOW is Thursday 24 December, 2 pm
        ("tomorrow", "09:00", datetime(2026, 12, 25, 9, 0)),
        ("tomorrow", None, datetime(2026, 12, 25, 9, 0)),
        ("today", "18:00", datetime(2026, 12, 24, 18, 0)),
        ("today", None, datetime(2026, 12, 24, 14, 0)),
        ("sunday", "07:00", datetime(2026, 12, 27, 7, 0)),
        ("thursday", "18:00", datetime(2026, 12, 24, 18, 0)),
        ("thursday", "10:00", datetime(2026, 12, 31, 10, 0)),
        ("thursday", None, datetime(2026, 12, 24, 14, 0)),
    ],
)
def test_named_days(named, value, expected):
    time = When(type="depart_at" if value else "now", value=value, day=named)
    assert start_time(time, NOW) == expected.replace(tzinfo=IST)


def test_a_new_time_stays_on_the_named_day():
    session = Session()
    sunday = {"type": "depart_at", "value": "10:00", "day": "sunday"}
    session.add(said("Kurla", "Versova", "train", time=sunday), NOW)
    time = {"type": "depart_at", "value": "18:00"}
    asked = session.add(said(mode="any", time=time, follow_up=True), NOW)
    assert start_time(asked.time, session.time_given).day == 27


def test_a_place_that_nobody_said_is_left_out():
    asked = day("Gateway of India", "Taj Mahal", origin="Dadar")
    text = "from Dadar I want to see Gateway of India"
    assert not_said(asked, text) == ["stops"]
    kept = _without(asked, ["stops"], text)
    assert [visit.place for visit in kept.stops] == ["Gateway of India"] and kept.origin == "Dadar"
