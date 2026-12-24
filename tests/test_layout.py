"""How a trip is laid out, which bus may beat it, and the buttons under it."""

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from app import orchestrator
from app.replies import render
from app.replies.markup import bold, italic, plain, to_html
from app.sessions.store import Session
from app.stops.resolver import Place
from app.transit import otp
from app.transit.buses import Bus, BusStops, NoBusData
from app.transit.otp import IST, Journey, Ride
from app.transit.railradar import Status
from app.understanding.schema import Query

NOW = datetime(2026, 12, 24, 14, 0, tzinfo=IST)
TRAIN, METRO = (None, "Central line"), ("1", None)


def at(minutes: int) -> datetime:
    return NOW + timedelta(minutes=minutes)


def ride(line, a, b, leaves, arrives, towards=None) -> Ride:
    stop = "metro:x" if line == METRO else "rail:x"
    return Ride("RAIL", line, towards or b, a, b, at(leaves), at(arrives), stop=stop)


def trip(*rides: Ride, walks=()) -> Journey:
    ends = rides[0].departs, rides[-1].arrives
    return Journey(*ends, rides, "Kanjur Marg", "Andheri", 0, 0, walks)


def with_change(leaves: int, towards="Thane", change_at="Ghatkopar", walks=()) -> Journey:
    return trip(
        ride(TRAIN, "Kanjur Marg", "Ghatkopar", leaves, leaves + 7, towards),
        ride(METRO, change_at, "Andheri", leaves + 11, leaves + 28),
        walks=walks,
    )


def bus(leaves: int, arrives: int, live=True, walk_before=0, walk_after=0) -> Bus:
    stops = "Kanjurmarg Stn", "Andheri Stn"
    return Bus("332", "x", *stops, at(leaves), at(arrives), live, walk_before, walk_after)


class Stations:
    def find(self, name, mode="any"):
        return Place((name,))

    def name(self, stop, language):
        return stop

    def translate(self, name, language):
        return name


class FakeBuses:
    def __init__(self, found=(), direct=True, station="rail:x", error=False):
        self.found, self.is_direct, self.station, self.error = list(found), direct, station, error
        self.asked = []

    def find(self, name, stations):
        self.asked.append(name)
        return BusStops({name: 0.0}, self.station)

    def direct(self, a, b, day):
        if self.error:
            raise NoBusData
        return self.is_direct

    async def next(self, *args):
        return self.found


def question(**changes) -> Query:
    fields = {
        "heard": None,
        "language": "en",
        "intent": "plan_trip",
        "origin": "Kanjur Marg",
        "destination": "Andheri",
        "mode": "any",
        "route": None,
        "time": {"type": "now", "value": None},
        "follow_up": False,
    }
    return Query(**fields | changes)


@pytest.fixture
def ask(monkeypatch):
    def send(found, buses, session=None, delay=None, **changes) -> str:
        async def journeys(*args, **kwargs):
            return found

        async def statuses(trains, now):
            return {found[0].rides[0]: Status("upcoming", "", delay, "2")} if delay else {}

        monkeypatch.setattr(otp, "journeys", journeys)
        monkeypatch.setattr(orchestrator.railradar, "statuses", statuses)
        monkeypatch.setattr(orchestrator, "buses", buses)
        asked = question(**changes)
        return plain(asyncio.run(orchestrator.answer(asked, Stations(), session, NOW)))

    return send


def test_the_whole_layout(ask):
    found = [with_change(13), with_change(18), with_change(27, towards="Kurla")]
    assert ask(found, FakeBuses(direct=False)) == (
        "🚆🚇 Kanjur Marg → Andheri\n"
        "Fastest: 28 min, 1 change\nLeave 14:13, reach 14:41\n\n"
        "🚆 14:13 Kanjur Marg\nCentral line towards Thane\nGet off at Ghatkopar, 14:20\n\n"
        "🚇 14:24 Ghatkopar\nMetro line 1 towards Andheri\nGet off at Andheri, 14:41\n\n"
        "Same route, later\n14:18 → 14:46\n14:27 → 14:55, towards Kurla\n\n"
        "🕒 As per timetable, not live."
    )


def test_different_routes_are_separate_options(ask):
    direct = [trip(ride(TRAIN, "Kanjur Marg", "Andheri", n, n + 26)) for n in (20, 30)]
    text = ask([with_change(13), *direct], FakeBuses(direct=False))
    title, first, second, _ = text.split(render.DIVIDER)
    assert "Option" not in title
    # The later one takes 26 minutes, so the first is not called the fastest
    assert first.startswith("\n\nOption 1\nArrives first: 28 min, 1 change\nLeave 14:13")
    assert "Same route" not in first
    assert second == (
        "\n\nOption 2\n26 min, direct\nLeave 14:20, reach 14:46\n\n"
        "🚆 14:20 Central line towards Andheri\n\nSame route, later\n14:30 → 14:56\n\n"
    )


def test_at_most_two_options(ask):
    ways = [with_change(13), with_change(18, change_at="Asalpha")]
    third = trip(ride(TRAIN, "Kanjur Marg", "Andheri", 30, 60))
    text = ask([*ways, third], FakeBuses())
    assert "Option 2" in text and "Option 3" not in text and "14:30" not in text


def test_a_live_bus_that_is_sooner_is_shown_first(ask):
    text = ask([with_change(13)], FakeBuses([bus(4, 25, live=False), bus(5, 30)]))
    assert "Fastest" not in text
    assert (
        "Bus 332 may be faster\nKanjurmarg Stn → Andheri Stn\n🟢 14:05 (live) → about 14:30" in text
    )
    assert text.index("332") < text.index("Central line")


def test_a_bus_without_live_times_comes_with_a_warning(ask):
    text = ask([with_change(13)], FakeBuses([bus(4, 25, live=False)]))
    assert "14:04 → about 14:25\nFrom the timetable only, so it may not come." in text


@pytest.mark.parametrize(
    "slow",
    [bus(5, 41), bus(5, 39, walk_after=3), bus(5, 30, walk_before=6)],
    ids=["same time", "walk at the end", "too far to catch"],
)
def test_buses_that_are_no_faster_are_left_out(ask, slow):
    text = ask([with_change(13)], FakeBuses([slow]))
    assert "332" not in text
    assert "Fastest: 28 min" in text


def test_nothing_is_called_fastest_without_comparing(ask):
    for buses, changes in (
        (FakeBuses(error=True), {}),
        (FakeBuses([bus(1, 2)]), {"mode": "train"}),
        (FakeBuses([bus(1, 2)]), {"intent": "next_arrival"}),
        (FakeBuses([bus(1, 2)]), {"time": {"type": "arrive_by", "value": "15:00"}}),
    ):
        text = ask([with_change(13)], buses, **changes)
        assert "\n28 min, 1 change" in text
        assert "332" not in text


def test_arriving_by_a_time_shows_the_last_one_first(ask):
    time = {"type": "arrive_by", "value": "15:00"}
    text = ask([with_change(13), with_change(27), with_change(18)], FakeBuses(), time=time)
    assert "Leave 14:27, reach 14:55" in text
    assert "Same route, earlier\n14:18 → 14:46\n14:13 → 14:41" in text


def test_a_late_first_train_moves_its_own_times_only(ask):
    text = ask([with_change(13)], FakeBuses(), delay=2)
    assert "26 min, 1 change\nLeave 14:15, reach 14:41" in text
    assert "🔴 2 min late, leaves 14:15\nGet off at Ghatkopar, 14:22" in text
    direct = trip(ride(TRAIN, "Kanjur Marg", "Andheri", 20, 46))
    assert "Leave 14:27, reach 14:53" in ask([direct], FakeBuses(), delay=7)


def test_a_late_first_train_may_miss_the_next(ask):
    assert "may miss" not in ask([with_change(13)], FakeBuses(), delay=2)
    assert "may miss" in ask([with_change(13)], FakeBuses(), delay=3)


def test_walking_between_stations(ask):
    far = with_change(13, change_at="Asalpha", walks=(2,))
    assert "🚶 Walk 2 min to 🚇 Asalpha" in ask([far], FakeBuses())
    assert "may miss" in ask([far], FakeBuses(), delay=1)
    same_name = with_change(13, walks=(3,))
    assert "🚶 Walk 3 min to 🚇 Ghatkopar" in ask([same_name], FakeBuses())
    assert "Walk" not in ask([with_change(13, walks=(1,))], FakeBuses())


def test_long_names_are_shortened(ask):
    long = "Chhatrapati Shivaji Maharaj Terminus"
    text = ask([with_change(13, towards=long)], FakeBuses())
    assert "Central line towards CSMT" in text


def test_every_text_exists_in_every_language():
    for language in ("hi", "mr"):
        for key, english in render.TEXT["en"].items():
            text = render.TEXT[language][key]
            fields = [{part.split("}")[0] for part in t.split("{")[1:]} for t in (english, text)]
            assert fields[0] == fields[1], (language, key)


def test_markup_cannot_be_broken_or_faked():
    assert to_html(bold("a & b") + italic("<c>")) == "<b>a &amp; b</b><i>&lt;c&gt;</i>"
    assert to_html("<b>typed</b>") == "&lt;b&gt;typed&lt;/b&gt;"
    assert to_html("\x01never closed") == "never closed"
    assert plain(bold("a") + italic("b")) == "ab"


def buttons(ask, found, buses, **changes) -> list[str]:
    session = Session()
    ask(found, buses, session, **changes)
    return session.buttons


def test_only_buttons_that_would_work_are_offered(ask):
    found = [with_change(13)]
    assert buttons(ask, found, FakeBuses()) == ["later", "back", "bus"]
    assert buttons(ask, found, FakeBuses(), mode="train") == ["later", "back", "bus"]
    assert buttons(ask, found, FakeBuses(direct=False)) == ["later", "back"]
    assert buttons(ask, found, FakeBuses(error=True)) == ["later", "back"]
    assert buttons(ask, [], FakeBuses()) == ["bus"]
    assert buttons(ask, found, FakeBuses([bus(5, 30)]), mode="bus") == ["later", "back", "train"]
    assert buttons(ask, found, FakeBuses([bus(5, 30)], station=None), mode="bus") == [
        "later",
        "back",
    ]
    assert buttons(ask, found, FakeBuses(), mode="bus") == ["train"]
    assert buttons(ask, found, FakeBuses(), origin=None) == []


def test_what_each_button_asks():
    def press(*names, **changes):
        session = Session()
        session.add(question(language="mr", **changes), NOW)
        session.arrives = at(40)
        for name in names:
            asked = session.press(name)
            result = session.add(asked, NOW)
        return result, asked, session

    asked, sent, _ = press("later")
    assert (asked.origin, asked.destination, sent.time.type) == ("Kanjur Marg", "Andheri", "later")
    assert (asked.language, asked.intent) == ("mr", "plan_trip")
    asked, _, session = press("back")
    assert (asked.origin, asked.destination) == ("Andheri", "Kanjur Marg")
    assert session.not_before == at(40)
    assert press("bus", mode="train")[0].mode == "bus"
    asked = press("train", mode="bus", route="332")[0]
    assert (asked.mode, asked.route) == ("any", None)
    assert press("later", mode="bus", route="332")[0].route == "332"


def test_buses_are_compared_to_the_place_the_trip_goes_to(ask):
    buses = FakeBuses()
    ask([with_change(13)], buses, destination="airport")
    assert buses.asked == ["Kanjur Marg", "Andheri"]  # where the trip found really ends


def test_minutes_agree_with_the_times_shown(ask):
    first, second = with_change(13).rides
    first = replace(first, departs=first.departs + timedelta(seconds=50))
    second = replace(second, arrives=second.arrives + timedelta(seconds=5))
    text = ask([trip(first, second)], FakeBuses())
    assert "28 min, 1 change\nLeave 14:13, reach 14:41" in text
