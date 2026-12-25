"""Sharing a location: what is near it, and trips from it."""

import asyncio
from datetime import datetime, timedelta

import pytest

from app import orchestrator
from app.replies.markup import plain, to_html
from app.replies.render import say
from app.sessions.store import Session
from app.stops.landmarks import PIN, km, pin
from app.stops.resolver import FEEDS, Place
from app.stops.services import Services
from app.transit import otp
from app.transit.buses import Bus, BusStops, NoBusData
from app.transit.otp import IST, Departure, Journey, Ride
from app.transit.railradar import Status
from app.understanding.schema import Query

NOW = datetime(2026, 12, 24, 14, 0, tzinfo=IST)
HERE = pin(19.0, 72.88)
WHERE = {"rail:Dadar": (19.01, 72.88), "rail:Thane": (19.2, 72.88), "metro:Saki": (19.05, 72.88)}


def at(minutes: int) -> datetime:
    return NOW + timedelta(minutes=minutes)


class Stations:
    pin = None
    where = WHERE

    def __init__(self):
        self.names = {stop: {"en": stop.split(":")[1]} for stop in WHERE}

    def with_pin(self, spot):
        self.pin = spot
        return self

    def spot(self, name):
        return self.pin if name == PIN else None

    def find(self, name, mode="any"):
        stops = [
            s for s in WHERE if s.endswith(f":{name}") and mode in ("any", FEEDS[s[: s.index(":")]])
        ]
        return Place(tuple(stops)) if stops else None

    def nearest(self, spot, feed):
        return sorted((self.km(spot, s), s) for s in WHERE if s.startswith(feed))

    def near(self, name, mode="any"):
        spot = self.spot(name)
        return Place((self.nearest(spot, "rail")[0][1],), spot) if spot else None

    def km(self, spot, stop):
        return km((spot.lat, spot.lon), WHERE[stop])

    def road_km(self, spot, stop):
        return 1.3 * self.km(spot, stop)

    def name(self, stop, language):
        return stop.split(":")[1]

    def translate(self, name, language):
        return name


class Buses:
    def __init__(self, found=(), stops=None, error=False):
        self.found, self.stops, self.error = list(found), stops or {}, error

    def near(self, spot, within=0.8):
        if self.error:
            raise NoBusData
        return self.stops

    def by_name(self, stops):
        return {name: BusStops({name: away}) for name, away in stops.items()}

    def find(self, name, stations):
        return BusStops({name: 0.0}) if self.stops else None

    async def next(self, *args):
        return self.found


@pytest.fixture
def chat(monkeypatch):
    """One chat. Send a pin, or a question."""
    session, asked = Session(), []

    async def departures(stops, when, count):
        asked.append(when)
        return [
            Departure((None, "Central line"), towards, at(minutes), stop=stops[0])
            for minutes, towards in ((5, "Thane"), (18, "Thane"), (19, "Thane"), (30, "CSMT"))
        ]

    async def journeys(origins, destinations, *args, **kwargs):
        ride = Ride(
            "RAIL", (None, "Central line"), "x", "Dadar", "Thane", at(30), at(60), stop="rail:x"
        )
        return [Journey(at(30), at(60), (ride,), origins[0], destinations[0], 0, 0)]

    monkeypatch.setattr(otp, "departures", departures)
    monkeypatch.setattr(otp, "journeys", journeys)

    def send(what, buses=None, now=NOW, language="en") -> str:
        monkeypatch.setattr(orchestrator, "buses", buses or Buses())
        if isinstance(what, Query):
            work = orchestrator.answer(what, Stations(), session, now)
        else:
            work = orchestrator.share(what, language, Stations(), session, now)
        return plain(asyncio.run(work))

    send.session = session
    return send


def said(origin=None, destination=None, **changes) -> Query:
    fields = {
        "heard": None,
        "language": "en",
        "intent": "plan_trip",
        "origin": origin,
        "destination": destination,
        "mode": "any",
        "route": None,
        "via": None,
        "time": {"type": "now", "value": None},
        "follow_up": False,
    }
    return Query(**fields | changes)


def test_a_pin_shows_what_they_can_still_catch_each_way(chat):
    text = chat(HERE)
    # Dadar is 1.4 km by road, 20 minutes on foot: the 14:18 and 14:19 are gone by then
    assert text.startswith("📍 Near you\n\n🚆 Dadar · 20 min walk\n2:30 → CSMT")
    assert "2:18" not in text and "2:19" not in text
    assert "Saki" not in text  # 5.6 km away
    assert text.endswith(plain(say("where_to", "en")))


def test_buses_near_a_pin(chat):
    def bus(minutes, route):
        return Bus(route, "Kurla", "Tilak Road", None, at(minutes), None, True, 4)

    buses = Buses([bus(2, "10"), bus(6, "11"), bus(9, "11")], {"Tilak Road": 0.3})
    text = chat(HERE, buses)
    assert "🚌 Tilak Road · 4 min walk\n2:06 Bus 11 · 🟢 live\n→ Kurla" in text
    assert "Bus 10" not in text and "2:09" not in text


def test_a_pin_still_works_without_bus_data(chat):
    assert "🚆 Dadar" in chat(HERE, Buses(error=True))


def test_a_pin_far_from_everything(chat):
    assert chat(pin(18.52, 73.85)) == plain(say("nothing_near", "en"))


def test_planner_down(chat, monkeypatch):
    async def down(*args):
        raise otp.PlannerDown

    monkeypatch.setattr(otp, "departures", down)
    assert f"20 min walk\n{plain(say('down', 'en'))}" in chat(HERE)


def test_a_place_after_the_pin_is_where_they_are_going(chat):
    chat(HERE)
    text = chat(said(None, "Thane", follow_up=True))
    # On foot to the station, for the 14:30
    assert text.startswith("🚆 Your location → Thane\nLeave 2:10 PM, reach 3:00 PM\n50 min\n\n")
    assert "1. 🚶 Walk 20 min to Dadar station\n\n2. 🚆 Take the 2:30" in text


def test_a_pin_answers_where_are_you_starting_from(chat):
    assert chat(said(None, "Thane", language="hi")) == plain(say("ask_origin", "hi"))
    assert "दोपहर 2:10 बजे निकलें" in chat(HERE, language="hi")
    assert chat.session.question.destination == "Thane"


def test_here_means_the_pin_until_it_is_old(chat):
    assert chat(said("here", "Thane")) == plain(say("ask_origin", "en"))
    assert "Leave 2:10 PM" in chat(HERE)
    assert "Leave 2:10 PM" in chat(said(None, "Thane"))
    late = NOW + timedelta(minutes=11)
    assert chat(said("यहाँ", "Dadar"), now=late).startswith("📍 Where are you")


def test_the_way_back_to_the_pin(chat):
    chat(HERE)
    chat(said(None, "Thane", follow_up=True))
    chat(chat.session.press("back"))
    assert chat.session.question.destination == PIN


def test_nearest_metro_waits_for_the_pin_and_then_shows_only_the_metro(chat):
    assert chat(said(intent="nearest_stop", mode="metro")) == plain(say("share", "en"))
    text = chat(HERE)
    assert "🚇 Saki" in text and "Dadar" not in text.split(plain(say("timetable", "en")))[0]


def test_nearest_stop_does_not_use_the_last_trip(chat):
    chat(said("Dadar", "Thane"))
    assert chat(said(intent="nearest_stop")) == plain(say("share", "en"))


def test_near_a_station_by_name(chat):
    text = chat(said(None, "Dadar", intent="nearest_stop"))
    assert text.startswith("📍 Near Dadar\n\n🚆 Dadar\n2:05 → Thane")


def test_the_context_for_gemini_has_no_coordinates(chat):
    chat(HERE)
    context = chat.session.context()
    assert PIN in context and "19.0" not in context and "72.8" not in context


def test_a_second_bus_stop_only_for_other_buses(chat):
    stops = {"Tilak Road": 0.1, "Next Door": 0.2}
    buses = Buses([Bus("11", "Kurla", "x", None, at(9), None, False)], stops)
    text = chat(HERE)
    text = chat(said("Dadar", intent="nearest_stop", mode="bus"), buses)
    assert "Tilak Road" in text and "Next Door" not in text


def test_a_late_train_shows_when_it_will_leave(chat, monkeypatch):
    async def statuses(trains, now):
        return {t: Status("upcoming", "", 6, "2") for t in trains if t.towards == "CSMT"}

    monkeypatch.setattr(orchestrator.railradar, "statuses", statuses)
    assert "2:30 → CSMT · 🔴 6 min late (2:36)" in chat(HERE)


@pytest.fixture
def mapped(tmp_path, monkeypatch):
    path = tmp_path / "services.csv"
    path.write_text(
        "kind,en,hi,mr,lat,lon,emergency\n"
        "hospital,City Hospital,,,19.001,72.88,\n"
        "hospital,Next Hospital,,,19.002,72.88,\n"
        "hospital,Big Hospital,बड़ा अस्पताल,,19.02,72.88,yes\n"
        "police,,,,19.01,72.88,\n"
        "police,Far Police Station,,,19.2,72.88,\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(orchestrator, "services", Services(path))


def labels(chat) -> list[str]:
    return [label for label, _ in chat.session.places]


def test_the_services_button(chat, mapped):
    chat(HERE)
    assert chat.session.buttons == ["services"]
    text = chat(chat.session.press("services"))
    assert plain(say("emergency", "en")) in text
    assert labels(chat) == [
        "🏥 150 m · City Hospital",
        "🏥 3 km · emergency ward · Big Hospital",
        "👮 1.5 km · Police station",
    ]
    # The trip they were asked about goes on
    assert "Leave 2:10 PM" in chat(said(None, "Thane", follow_up=True))
    assert chat.session.places == []


def test_asking_for_a_service_waits_for_the_place(chat, mapped):
    text = chat(said(intent="nearest_stop", service="hospital", language="hi"))
    assert text == plain(f"{say('emergency', 'hi')}\n\n{say('share', 'hi')}")
    text = chat(HERE, language="hi")
    assert "बड़ा अस्पताल" in labels(chat)[2] and "2:30" not in text
    assert "Leave 2:10 PM" in chat(said(None, "Thane", follow_up=True))


def test_the_place_can_be_typed_instead(chat, mapped):
    chat(said(intent="nearest_stop", service="police"))
    text = chat(said("Dadar", intent="plan_trip", follow_up=True))
    assert text.startswith("📍 Near Dadar") and labels(chat) == ["👮 50 m · Police station"]


def test_no_service_around_still_gives_112(chat, mapped):
    text = chat(said("Dadar", intent="nearest_stop", service="toilet"))
    assert "112" in text and plain(say("no_service", "en")) in text


def test_the_link_does_not_hold_their_location(mapped):
    session = Session()
    ask = Query(**said(intent="nearest_stop", service="hospital").model_dump())
    session.share(HERE, NOW)
    html = to_html(asyncio.run(orchestrator.answer(ask, Stations(), session, NOW)))
    assert "query=hospital+near+me" in html and "19.0," not in html


@pytest.mark.parametrize(
    "delay, shown",
    [
        (0, "2:30 → CSMT · 🟢 On time"),
        (6, "2:30 → CSMT · 🔴 6 min late (2:36)"),
        (-4, "2:30 → CSMT · 🟡 4 min early (2:26)"),
    ],
)
def test_live_trains_say_so_in_words(chat, monkeypatch, delay, shown):
    async def statuses(trains, now):
        return {t: Status("upcoming", "", delay, "2") for t in trains if t.towards == "CSMT"}

    monkeypatch.setattr(orchestrator.railradar, "statuses", statuses)
    assert shown in chat(HERE)


def test_every_place_we_offer_can_be_shown_on_a_map(chat, mapped):
    chat(HERE)
    assert chat.session.places == [("🗺️ 🚆 Dadar", "stop:rail:Dadar")]
    assert orchestrator.on_map("stop:rail:Dadar", "hi", Stations()) == orchestrator.OnMap(
        "Dadar", "रेलवे स्टेशन", 19.01, 72.88
    )
    chat(chat.session.press("services"))
    shown = [orchestrator.on_map(code, "en", Stations()) for _, code in chat.session.places]
    assert [place.title for place in shown] == ["City Hospital", "Big Hospital", "Police station"]
    assert shown[0].lat == 19.001


@pytest.mark.parametrize("code", ["", "stop:", "stop:rail:Nowhere", "hospital:1,2", "hospital:x"])
def test_a_button_for_a_place_we_do_not_have(chat, mapped, code):
    assert orchestrator.on_map(code, "en", Stations()) is None
