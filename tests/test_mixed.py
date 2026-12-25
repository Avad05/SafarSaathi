"""Trips that join a bus and a train."""

import asyncio
from datetime import datetime, timedelta

import pytest

from app import orchestrator
from app.replies.markup import plain
from app.replies.render import TEXT, say
from app.sessions.store import Session
from app.stops.landmarks import Spot, km
from app.stops.resolver import Place
from app.transit import mixed, otp
from app.transit.buses import Bus, BusStops
from app.transit.mixed import End
from app.transit.otp import IST, Journey, Ride
from app.transit.railradar import Status
from app.understanding.schema import Query

NOW = datetime(2026, 12, 25, 14, 0, tzinfo=IST)
WHERE = {"rail:KJ": (19.13, 72.93), "rail:VK": (19.11, 72.93), "rail:CCG": (18.93, 72.83)}
NAMES = {"rail:KJ": "Kanjur Marg", "rail:VK": "Vikhroli", "rail:CCG": "Churchgate"}
POWAI = Spot({"en": "Powai"}, 19.12, 72.90, 3)
HOME, SHOP = BusStops({"home": 0.0}), BusStops({"shop": 0.0})


def at(minutes: int) -> datetime:
    return NOW + timedelta(minutes=minutes)


def bus(leaves, arrives, live=False, before=0, after=0, stops=("Powai Lake", "Kanjur Stop")):
    return Bus("602", "Kanjur Depot", *stops, at(leaves), at(arrives), live, before, after)


def ride(leaves, arrives, a="Kanjur Marg", b="Churchgate", number="1") -> Ride:
    return Ride("RAIL", (None, "Central line"), b, a, b, at(leaves), at(arrives), number, "rail:x")


class Buses:
    """Buses between Powai and the stations. Each list is what runs that way."""

    def __init__(self, to=None, back=(), direct=()):
        self.to, self.back, self.direct = to or {}, list(back), list(direct)

    def links(self, place, back=False):
        near = self.to if not back else {"rail:KJ": self.back}
        return {s: (20.0, BusStops({s: 0.0}, s)) for s in near}

    def where(self, place):
        return [(POWAI.lat, POWAI.lon)]

    def near(self, spot, within=0.8):
        return HOME.stops

    def find(self, name, stations):
        return {"Powai": HOME, "Gorai": SHOP}.get(name, BusStops({"end": 0.0}, "rail:CCG"))

    async def next(self, origin, destination, route, start, now, until=None):
        [a], [b] = origin.stops, destination.stops
        found = self.to.get(b) if a in ("home", "shop") else self.back
        found = self.direct if b == "end" or a == "end" else found
        return [x for x in found if x.departs >= start and (not until or x.arrives <= until)]


class Stations:
    pin = None
    where = WHERE

    def find(self, name, mode="any"):
        return Place(("rail:CCG",)) if name == "Churchgate" else None

    def near(self, name, mode="any"):
        return Place(("rail:KJ", "rail:VK"), POWAI) if name == "Powai" else None

    def spot(self, name):
        return POWAI if name == "Powai" else None

    def road_km(self, spot, stop):
        return 1.3 * km((spot.lat, spot.lon), WHERE[stop])

    def name(self, stop, language):
        return NAMES[stop]

    def translate(self, name, language):
        return name


@pytest.fixture
def trains(monkeypatch):
    """Trains from each station, and what RailRadar says about them."""
    table: dict[str, list[tuple[Ride, ...]]] = {}
    live: dict[Ride, Status] = {}
    asked: list[Ride] = []

    async def journeys(origins, destinations, when, mode="any", arrive_by=False, count=5, via=()):
        return [
            Journey(rides[0].departs, rides[-1].arrives, rides, a, b, 0, 0)
            for a in origins
            for b in destinations
            for rides in table.get(a, [])
            if (rides[-1].arrives <= when if arrive_by else rides[0].departs >= when)
        ][:count]

    async def statuses(some, now):
        asked.extend(some)
        return {t: live[t] for t in some if t in live}

    monkeypatch.setattr(otp, "journeys", journeys)
    monkeypatch.setattr(mixed.railradar, "statuses", statuses)
    return table, live, asked


def one_line(text: str) -> str:
    return " ".join(plain(text).split())


def find(buses, start=NOW, back=False, arrive_by=False):
    ends = End({}, HOME), End({"rail:CCG": 0})
    ends = ends[::-1] if back else ends
    return asyncio.run(mixed.find(buses, ends, start, NOW, "any", Stations(), arrive_by))


def test_the_last_bus_that_still_catches_the_train(trains):
    trains[0]["rail:KJ"] = [(ride(40, 80),), (ride(60, 100),)]
    trip = find(Buses({"rail:KJ": [bus(5, 15), bus(20, 30), bus(28, 38)]}))
    # 14:28 gets in two minutes before the train: too tight
    assert (trip.before.departs, trip.ends) == (at(20), at(80))


def test_a_bus_they_can_not_walk_to_in_time_is_left_out(trains):
    trains[0]["rail:KJ"] = [(ride(40, 80),), (ride(60, 100),)]
    trip = find(Buses({"rail:KJ": [bus(5, 15, before=8), bus(35, 45)]}))
    assert (trip.before.departs, trip.ends) == (at(35), at(100))


def test_the_station_that_gets_them_there_first(trains):
    trains[0].update({"rail:KJ": [(ride(60, 100),)], "rail:VK": [(ride(30, 70),)]})
    trip = find(Buses({"rail:KJ": [bus(5, 15)], "rail:VK": [bus(5, 20)]}))
    assert trip.journey.origin == "rail:VK"


def test_a_bus_from_the_last_station(trains):
    trains[0]["rail:CCG"] = [(ride(10, 50, "Churchgate", "Kanjur Marg"),)]
    trip = find(Buses(back=[bus(51, 60), bus(55, 65, after=4)]), back=True)
    # 14:51 leaves a minute after the train gets in
    assert (trip.before, trip.after.departs, trip.ends) == (None, at(55), at(69))


def test_a_cancelled_train_is_not_used(trains):
    table, live, _ = trains
    first, second = ride(30, 70), ride(50, 90, number="2")
    table["rail:KJ"] = [(first,), (second,)]
    live[first] = Status("cancelled", "", 0, None)
    trip = find(Buses({"rail:KJ": [bus(5, 15)]}))
    assert trip.journey.rides == (second,)


def test_a_late_train_can_miss_the_bus_after_it(trains):
    table, live, _ = trains
    train = ride(10, 50, "Churchgate", "Kanjur Marg")
    table["rail:CCG"] = [(train,)]
    live[train] = Status("upcoming", "", 10, None)
    trip = find(Buses(back=[bus(55, 65), bus(75, 85)]), back=True)
    assert trip.after.departs == at(75)


def test_live_times_are_only_asked_for_trains_we_would_show(trains):
    trains[0]["rail:KJ"] = [(ride(30 + n, 70 + n, number=str(n)),) for n in range(3)]
    find(Buses({"rail:KJ": [bus(5, 15)]}))
    assert len(trains[2]) == 1


def test_arriving_by_a_time_sets_off_as_late_as_possible(trains):
    trains[0]["rail:KJ"] = [(ride(m, m + 40),) for m in range(20, 200, 20)]
    buses = Buses({"rail:KJ": [bus(m, m + 10) for m in range(5, 200, 10)]})
    trip = find(buses, start=at(125), arrive_by=True)
    assert (trip.starts, trip.ends) == (at(65), at(120))
    assert find(buses, start=at(30), arrive_by=True) is None


def test_no_bus_means_no_trip(trains):
    trains[0]["rail:KJ"] = [(ride(30, 70),)]
    assert find(Buses({"rail:KJ": []})) is None
    walk = End({"rail:KJ": 0}), End({"rail:CCG": 0})
    assert asyncio.run(mixed.find(Buses(), walk, NOW, NOW, "any", Stations())) is None


def question(origin="Powai", destination="Churchgate", **changes) -> Query:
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


@pytest.fixture
def chat(trains, monkeypatch):
    session = Session()

    def send(what, buses) -> str:
        monkeypatch.setattr(orchestrator, "buses", buses)
        asked = session.press(what) if isinstance(what, str) else what
        return plain(asyncio.run(orchestrator.answer(asked, Stations(), session, NOW)))

    send.session = session
    return send


def test_the_reply_goes_step_by_step(chat, trains):
    trains[0]["rail:KJ"] = [(ride(30, 70),)]
    text = chat(question(), Buses({"rail:KJ": [bus(10, 20, live=True, before=5, after=4)]}))
    assert text == (
        "🚌🚆 Powai → Churchgate\nLeave 2:05 PM, reach 3:10 PM\n1 h 5 min · 1 change\n\n"
        "1. 🚶 Walk 5 min\nto Powai Lake bus stop\n\n"
        "2. 🚌 Take bus 602 at 2:10\nTowards Kanjur Depot\n🟢 Live time\n"
        "Get off at Kanjur Stop at about 2:20\n\n"
        "3. 🚶 Walk 4 min\nto Kanjur Marg station\n\n"
        "4. 🚆 Take the 2:30 Churchgate local\nCentral line\nGet off at Churchgate at 3:10\n\n"
        + plain(say("near_live", "en"))
    )
    assert chat.session.buttons == ["later", "back", "auto"]


def test_an_auto_is_mentioned_only_if_it_saves_time(chat, trains):
    trains[0]["rail:KJ"] = [(ride(35, 60),), (ride(50, 85),)]
    buses = Buses({"rail:KJ": [bus(30, 40)]})
    assert "you reach at about 3:00 PM" in chat(question(), buses)
    text = chat("auto", buses)
    assert "🚌" not in text
    # They set off for the station in time for the 14:35
    assert "1. 🛺 Take an auto or taxi" in text and "Take the 2:35 Churchgate local" in text
    assert "reach 3:00 PM" in text


def test_a_much_slower_bus_is_not_the_answer(chat, trains):
    trains[0]["rail:KJ"] = [(ride(35, 60),), (ride(120, 155),)]
    text = chat(question(), Buses({"rail:KJ": [bus(100, 110)]}))
    assert "🚌" not in text


def test_later_trips_start_after_the_bus_shown(chat, trains):
    trains[0]["rail:KJ"] = [(ride(30, 70),), (ride(60, 100),)]
    buses = Buses({"rail:KJ": [bus(10, 20), bus(40, 50)]})
    assert "Leave 2:10 PM, reach 3:10 PM" in chat(question(), buses)
    assert "Leave 2:40 PM, reach 3:40 PM" in chat("later", buses)


def test_a_direct_bus_is_better_unless_it_is_much_slower(chat, trains):
    trains[0]["rail:KJ"] = [(ride(30, 70),)]
    to = {"rail:KJ": [bus(10, 20)]}
    direct = bus(5, 75, stops=("Powai Lake", "Church Stop"))
    assert "Church Stop" in chat(question(), Buses(to, direct=[direct]))
    slow = bus(5, 140, stops=("Powai Lake", "Church Stop"))
    text = chat(question(), Buses(to, direct=[slow]))
    assert "Church Stop" not in text and "Kanjur Marg" in text
    assert chat.session.buttons[-1] == "bus"
    assert "Church Stop" in chat("bus", Buses(to, direct=[slow]))


def test_a_place_known_only_as_a_bus_stop(chat, trains):
    trains[0]["rail:KJ"] = [(ride(30, 70),)]
    buses = Buses({"rail:KJ": [bus(10, 20)]})
    assert "Gorai → Churchgate" in chat(question("Gorai"), buses)
    # Asked for a bus, they should know why there is a train in the answer
    text = chat(question("Gorai", mode="bus"), buses)
    assert text.startswith(plain(say("no_direct_short", "en")))


@pytest.mark.parametrize("language", TEXT)
def test_every_language(chat, trains, language):
    trains[0]["rail:KJ"] = [(ride(30, 70),)]
    text = chat(question(language=language), Buses({"rail:KJ": [bus(10, 20)]}))
    # Nothing here is live, and it says so for the bus too
    assert "2:10" in text and one_line(say("timetable", language)) in one_line(text)
    assert one_line(say("bus_unsure", language)) in one_line(text)
