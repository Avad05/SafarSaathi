"""How a trip is laid out, which bus may beat it, and the buttons under it."""

import asyncio
import re
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from app import orchestrator
from app.replies import render
from app.replies.markup import MAY_BREAK, bold, card, fold, italic, plain, to_html
from app.sessions.store import Session
from app.stops.landmarks import Spot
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


POWAI = Spot({"en": "Powai", "hi": "पवई"}, 19.1, 72.9, 3)


class Stations:
    def __init__(self):
        self.where = {}

    def find(self, name, mode="any"):
        return None if name == "Powai" else Place((name,))

    def near(self, name, mode="any"):
        return Place(("Kanjur Marg", "Vikhroli"), POWAI) if name == "Powai" else None

    def road_km(self, spot, stop):
        return 3.2

    def name(self, stop, language):
        return stop

    def translate(self, name, language):
        return name


class FakeBuses:
    def __init__(self, found=(), station="rail:x", error=False):
        self.found, self.station, self.error = list(found), station, error
        self.asked = []

    def find(self, name, stations):
        self.asked.append(name)
        return BusStops({name: 0.0}, self.station)

    def near(self, spot, within=0.8):
        return {}

    def where(self, place):
        return []

    def links(self, place, back=False):
        return {}

    async def next(self, *args):
        if self.error:
            raise NoBusData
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
        "via": None,
        "time": {"type": "now", "value": None},
        "follow_up": False,
    }
    return Query(**fields | changes)


@pytest.fixture
def ask(monkeypatch):
    def send(found, buses, session=None, delay=None, through=(), **changes) -> str:
        async def journeys(*args, via=(), **kwargs):
            return list(through) if via else found

        async def statuses(trains, now):
            return {found[0].rides[0]: Status("upcoming", "", delay, "2")} if delay else {}

        monkeypatch.setattr(otp, "journeys", journeys)
        monkeypatch.setattr(orchestrator.railradar, "statuses", statuses)
        monkeypatch.setattr(orchestrator, "buses", buses)
        asked = question(**changes)
        send.marked = asyncio.run(orchestrator.answer(asked, Stations(), session, NOW))
        return plain(send.marked)

    return send


def cards(marked: str) -> list[str]:
    """What is set apart from the rest of a reply."""
    found = re.findall(r"<blockquote[^>]*>(.*?)</blockquote>", to_html(marked), flags=re.DOTALL)
    return [re.sub("<[^>]+>", "", text) for text in found]


def one_line(text: str) -> str:
    """For what may be broken into two lines on a phone."""
    return " ".join(text.split())


def test_the_whole_layout(ask):
    found = [with_change(13), with_change(18), with_change(27, towards="Kurla")]
    assert ask(found, FakeBuses()) == (
        "🚆🚇 Kanjur Marg → Andheri\n"
        "Leave 2:13 PM, reach 2:41 PM\n⚡ Fastest: 28 min · 1 change\n\n"
        "1. 🚆 Take the 2:13 Thane local\nCentral line\nGet off at Ghatkopar at 2:20\n\n"
        "2. 🚇 Take the 2:24 metro\nLine 1 towards Andheri\nGet off at Andheri at 2:41\n\n"
        "Next trains\n2:18 Thane local, reach 2:46\n2:27 Kurla local, reach 2:55\n\n"
        "🕒 From the timetable, not live."
    )
    assert [text.split("\n")[0] for text in cards(ask.marked)] == ["Next trains"]


def test_a_direct_trip_is_one_step(ask):
    direct = trip(ride(TRAIN, "Kanjur Marg", "Andheri", 20, 46))
    assert ask([direct], FakeBuses()) == (
        "🚆 Kanjur Marg → Andheri\nLeave 2:20 PM, reach 2:46 PM\n⚡ Fastest: 26 min · direct\n\n"
        "🚆 Take the 2:20 Andheri local\nCentral line\n\n🕒 From the timetable, not live."
    )


def test_another_way_is_in_a_card_of_its_own(ask):
    direct = [trip(ride(TRAIN, "Kanjur Marg", "Andheri", n, n + 26)) for n in (20, 30)]
    text = ask([with_change(13), *direct], FakeBuses())
    # The later one takes 26 minutes, so the first is not called the fastest
    assert "reach 2:41 PM\n28 min · 1 change\n\n1. " in text
    (way,) = cards(ask.marked)
    assert way == (
        "🚆 Another way: 26 min\nLeave 2:20 PM, reach 2:46 PM\nDirect\n\n"
        "🚆 Take the 2:20 Andheri local\nCentral line\n\n"
        "Next trains\n2:30 Andheri local, reach 2:56"
    )


def test_what_a_closed_card_shows_is_never_blank(ask):
    """It shows three lines until they tap it."""
    direct = trip(ride(TRAIN, "Kanjur Marg", "Andheri", 20, 46))
    for language in ("en", "hi", "mr"):
        ask([with_change(13), direct], FakeBuses(), language=language)
        (way,) = cards(ask.marked)
        assert all(way.split("\n")[:3])


def test_at_most_two_ways(ask):
    ways = [with_change(13), with_change(18, change_at="Asalpha")]
    third = trip(ride(TRAIN, "Kanjur Marg", "Andheri", 30, 60))
    text = ask([*ways, third], FakeBuses())
    assert text.count("Another way") == 1 and "2:30" not in text


def test_a_live_bus_that_is_sooner_is_shown_first(ask):
    text = ask([with_change(13)], FakeBuses([bus(4, 25, live=False), bus(5, 30)]))
    assert "Fastest" not in text
    [card] = cards(ask.marked)
    assert card == (
        "🚌 Bus 332 may be faster\nLeaves 2:05, reach about 2:30\n🟢 Live time\n"
        "From Kanjurmarg Stn to Andheri Stn"
    )
    assert text.index("332") < text.index("Take the")


def test_a_bus_without_live_times_comes_with_a_warning(ask):
    text = ask([with_change(13)], FakeBuses([bus(4, 25, live=False)]))
    assert "🟢" not in text
    assert (
        "\nLeaves 2:04, reach about 2:25\n🕒 Timetable only, so it may not come\n"
        in cards(ask.marked)[0]
    )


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
        assert "Fastest" not in text
        assert "\n28 min · 1 change" in text
        assert "332" not in text


def test_arriving_by_a_time_shows_the_last_one_first(ask):
    time = {"type": "arrive_by", "value": "15:00"}
    text = ask([with_change(13), with_change(27), with_change(18)], FakeBuses(), time=time)
    assert "Leave 2:27 PM, reach 2:55 PM" in text
    assert "Earlier trains\n2:18 Thane local, reach 2:46\n2:13 Thane local, reach 2:41" in text


def test_a_late_first_train_moves_its_own_times_only(ask):
    text = ask([with_change(13)], FakeBuses(), delay=2)
    assert "Leave 2:15 PM, reach 2:41 PM\n⚡ Fastest: 26 min · 1 change" in text
    # Its name stays as on the boards at the station
    assert "1. 🚆 Take the 2:13 Thane local\nPlatform 2 · Central line" in text
    assert "🔴 2 min late, leaves 2:15\nGet off at Ghatkopar at 2:22" in text
    direct = trip(ride(TRAIN, "Kanjur Marg", "Andheri", 20, 46))
    assert "Leave 2:27 PM, reach 2:53 PM" in ask([direct], FakeBuses(), delay=7)


def test_a_late_first_train_may_miss_the_next(ask):
    assert "may miss" not in ask([with_change(13)], FakeBuses(), delay=2)
    text = ask([with_change(13)], FakeBuses(), delay=3)
    assert "The first train is late,\nso you may miss this one" in text
    # We don't know which one they get then, so no promise
    assert one_line(text).count("reach 2:41 PM or later 1 change") == 1
    assert "Fastest" not in text


def test_next_trains_say_what_is_different_about_them(ask, monkeypatch):
    def by_dadar(leaves: int, towards: str, second: str) -> Journey:
        first = ride(TRAIN, "Kanjur Marg", "Dadar", leaves, leaves + 23, towards)
        return trip(first, ride((None, second), "Dadar", "Andheri", leaves + 30, leaves + 50))

    async def statuses(trains, now):
        return {found[1].rides[0]: Status("upcoming", "", 1, "4")}

    found = [
        by_dadar(13, "CSMT", "Western line"),
        by_dadar(18, "Parel", "Western line AC local"),  # needs another ticket
        by_dadar(27, "CSMT", "Western line"),
    ]
    ask(found, FakeBuses())
    monkeypatch.setattr(orchestrator.railradar, "statuses", statuses)
    text = plain(asyncio.run(orchestrator.answer(question(), Stations(), None, NOW)))
    assert (
        "Next trains\n2:18 Parel local, reach 3:08\nPlatform 4 · 🟢 On time\nthen Andheri AC local\n"
        "2:27 CSMT local, reach 3:17\n\n"
    ) in text


def test_walking_between_stations(ask):
    far = with_change(13, change_at="Asalpha", walks=(2,))
    text = ask([far], FakeBuses())
    assert "2. 🚶 Walk 2 min to Asalpha metro station 3. 🚇 Take the 2:24 metro" in one_line(text)
    assert "may miss" in ask([far], FakeBuses(), delay=1)
    same_name = with_change(13, walks=(3,))
    text = one_line(ask([same_name], FakeBuses()))
    assert "2. 🚶 Walk 3 min to Ghatkopar metro station" in text
    assert "Walk" not in ask([with_change(13, walks=(1,))], FakeBuses())


def test_changing_lines_in_one_station_is_no_walk_to_that_station(ask):
    """They are at Dadar already, so "walk to Dadar" would puzzle them."""
    western = ride((None, "Western line"), "Dadar", "Andheri", 45, 65, "Borivali")
    change = trip(ride(TRAIN, "Kanjur Marg", "Dadar", 13, 36, "CSMT"), western, walks=(7,))
    text = one_line(ask([change], FakeBuses()))
    assert "2. 🚶 Walk 7 min to the Western line platforms" in text
    assert "3. 🚆 Take the 2:45 Borivali local" in text


def test_long_names_are_shortened(ask):
    long = "Chhatrapati Shivaji Maharaj Terminus"
    text = ask([with_change(13, towards=long)], FakeBuses())
    assert "Take the 2:13 CSMT local\nCentral line" in text


def test_every_text_exists_in_every_language():
    for language in ("hi", "mr"):
        for key, english in render.TEXT["en"].items():
            text = render.TEXT[language][key]
            fields = [{part.split("}")[0] for part in t.split("{")[1:]} for t in (english, text)]
            assert fields[0] == fields[1], (language, key)


def test_no_text_shows_how_it_is_marked():
    for texts in render.TEXT.values():
        assert not [key for key, text in texts.items() if "**" in text or "|" in text]


@pytest.mark.parametrize(
    "time, english, hindi, marathi",
    [
        ("00:05", "12:05 AM", "रात 12:05", "रात्री 12:05"),
        ("04:10", "4:10 AM", "सुबह 4:10", "पहाटे 4:10"),
        ("06:30", "6:30 AM", "सुबह 6:30", "सकाळी 6:30"),
        ("12:00", "12:00 PM", "दोपहर 12:00", "दुपारी 12:00"),
        ("16:20", "4:20 PM", "शाम 4:20", "दुपारी 4:20"),
        ("18:05", "6:05 PM", "शाम 6:05", "संध्याकाळी 6:05"),
        ("23:59", "11:59 PM", "रात 11:59", "रात्री 11:59"),
    ],
)
def test_times_are_said_as_people_say_them(time, english, hindi, marathi):
    when = datetime.combine(NOW, datetime.strptime(time, "%H:%M").time(), IST)
    said = [render.clock(when, language) for language in ("en", "hi", "mr")]
    assert said == [english, hindi, marathi]


def test_the_part_of_the_day_is_not_repeated():
    evening, later, night = (NOW.replace(hour=h, minute=40) for h in (18, 19, 20))
    assert render.clock(later, "en", after=evening) == "7:40 PM"
    assert render.clock(later, "hi", after=evening) == "7:40"
    assert render.clock(night, "hi", after=evening) == "रात 8:40"
    assert render.clock(night, "mr", after=evening, about=True) == "रात्री अंदाजे 8:40"


def test_marathi_has_another_word_for_one_minute():
    assert plain(render.say("walk", "mr", n=1, x="दादर")) == "🚶 दादर पर्यंत 1 मिनिट चाला"
    assert render.say("leaves_in", "mr", n=1) == "⏰ 1 मिनिटात सुटेल"
    for n in (5, 11, 21):
        assert render.say("minutes", "mr", n=n) == f"{n} मिनिटे"
        assert render.say("leaves_in", "mr", n=n) == f"⏰ {n} मिनिटांत सुटेल"


def test_long_trips_are_given_in_hours():
    lengths = [render._length(timedelta(minutes=n), "en") for n in (59, 60, 61, 120, 125)]
    assert lengths == ["59 min", "60 min", "1 h 1 min", "2 h", "2 h 5 min"]


def test_ten_past_midnight_is_still_tonight():
    late = NOW.replace(hour=23, minute=50)
    after_midnight, morning = late + timedelta(minutes=20), late + timedelta(hours=5.5)
    assert render._day(after_midnight, late) == ""
    assert render.clock(morning, "en", render._day(morning, late)) == "5:20 AM tomorrow"
    assert render.clock(morning, "hi", render._day(morning, late)) == "कल सुबह 5:20"
    assert render._day(morning, after_midnight) == ""  # today, once it is past midnight
    # AM or PM only where it changes
    times = render._times([late, after_midnight, morning], late, "en")
    assert [plain(time) for time in times] == ["11:50", "12:10 AM", "5:20"]


def test_markup_cannot_be_broken_or_faked():
    assert to_html(bold("a & b") + italic("<c>")) == "<b>a &amp; b</b><i>&lt;c&gt;</i>"
    assert to_html("<b>typed</b>") == "&lt;b&gt;typed&lt;/b&gt;"
    assert to_html("\x01never closed") == "never closed"
    assert plain(bold("a") + italic("b")) == "ab"


def test_cards_are_always_closed_and_never_nested():
    """Telegram refuses the whole message otherwise."""
    text = card(f"{bold('a')} <b>") + fold("c\nd")
    assert to_html(text) == (
        "<blockquote><b>a</b> &lt;b&gt;</blockquote><blockquote expandable>c\nd</blockquote>"
    )
    assert to_html("\x06never closed") == "never closed"
    assert to_html(card(card("in another"))).count("<blockquote>") == 1
    assert to_html(bold(card("a"))) == "<blockquote>a</blockquote>"


def test_long_lines_break_where_we_say():
    """Or a phone would leave one word alone on the next line."""
    short, long = (
        f"Walk 7 min{MAY_BREAK}to {x} station" for x in ("Mulund", "Navi Mumbai Airport")
    )
    assert render._fit(short) == "Walk 7 min to Mulund station"
    assert render._fit(long) == "Walk 7 min\nto Navi Mumbai Airport station"
    assert plain(long) == to_html(long) == long.replace(MAY_BREAK, " ")
    assert render._dots("Platform 4", "Central line", "", "Line 1") == (
        "Platform 4 · Central line · Line 1"
    )
    assert render._dots("Platform 4", "Trans-Harbour line", "🔴 12 min late") == (
        "Platform 4 · Trans-Harbour line\n🔴 12 min late"
    )


def buttons(ask, found, buses, **changes) -> list[str]:
    session = Session()
    ask(found, buses, session, **changes)
    return session.buttons


def test_only_buttons_that_would_work_are_offered(ask):
    found = [with_change(13)]
    some = FakeBuses([bus(5, 30)])
    assert buttons(ask, found, some) == ["later", "back", "bus"]
    assert buttons(ask, found, some, mode="train") == ["later", "back", "bus"]
    assert buttons(ask, found, FakeBuses()) == ["later", "back"]
    assert buttons(ask, found, FakeBuses(error=True)) == ["later", "back"]
    assert buttons(ask, [], some) == ["bus"]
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
    assert "Leave 2:13 PM, reach 2:41 PM\n⚡ Fastest: 28 min · 1 change" in text


def via_thane(leaves: int, takes: int = 40) -> Journey:
    return trip(
        ride(TRAIN, "Kanjur Marg", "Thane", leaves, leaves + 15),
        ride((None, "Trans-Harbour line"), "Thane", "Andheri", leaves + 20, leaves + takes),
    )


def test_via_is_compared_with_the_fastest_way(ask):
    found = [with_change(13), with_change(18), via_thane(15, 60)]
    text = ask(found, FakeBuses(), through=[via_thane(15), via_thane(25)], via="Thane")
    assert text.startswith(
        "🔀 Going via Thane\ngets you there 14 min later.\n\n🚆🚇 Kanjur Marg → Andheri\n"
        "Leave 2:13 PM, reach 2:41 PM\n⚡ Fastest: 28 min · 1 change\n\n"
    )
    later, through = cards(ask.marked)
    assert later == "Next trains\n2:18 Thane local, reach 2:46"
    assert through.startswith("🚆 Via Thane: 40 min\nLeave 2:15 PM, reach 2:55 PM\n1 change\n\n1. ")
    assert through.endswith("Next trains\n2:25 Thane local, reach 3:05")


@pytest.mark.parametrize("language", render.TEXT)
def test_an_arrow_never_joins_two_times(ask, language):
    """People found "16:27 Kanjur Marg → 16:34 Ghatkopar" confusing."""
    found = [with_change(13), with_change(18), via_thane(15, 60), via_thane(25)]
    for buses in (FakeBuses([bus(5, 30)]), FakeBuses([bus(4, 25, live=False)])):
        text = ask(found, buses, language=language)
        assert "332" in text and "2:18" in text and "→" in text
        assert not re.search(r"\d:\d\d.*→.*\d:\d\d", text)


def test_later_after_via_skips_no_trains(ask):
    session = Session()
    found = [with_change(13), with_change(18)]
    ask(found, FakeBuses(), session, through=[via_thane(15), via_thane(45)], via="Thane")
    assert f"{session.shown_until:%H:%M}" == "14:18"


def test_via_when_arriving_by_a_time(ask):
    time = {"type": "arrive_by", "value": "15:00"}
    text = ask([with_change(30)], FakeBuses(), through=[via_thane(18)], via="Thane", time=time)
    assert "Going via Thane,\nyou need to leave 12 min earlier." in text


def test_via_a_place_the_best_way_already_goes_through(ask):
    text = ask([via_thane(5)], FakeBuses(), through=[via_thane(5)], via="Thane")
    assert text.startswith("🔀 The fastest way I found already goes via Thane.\n\n🚆 Kanjur Marg")
    assert "Via Thane" not in text
    # The same lines and stations, found at another time
    assert "already goes via" in ask(
        [via_thane(5)], FakeBuses(), through=[via_thane(9)], via="Thane"
    )


def test_no_way_via_a_place_is_said(ask):
    text = ask([with_change(13)], FakeBuses(), via="Thane")
    assert "I found no way via Thane around that time." in text
    assert "Leave 2:13 PM, reach 2:41 PM" in text


def test_via_is_never_ignored_by_bus(ask):
    text = ask([], FakeBuses([bus(5, 30)]), via="Thane", mode="bus")
    assert text.startswith("🚌 I can only look for direct buses, not ones via Thane.")
    assert "Bus 332" in text


def test_via_one_of_the_ends_changes_nothing(ask):
    text = ask([with_change(13)], FakeBuses(), via="Andheri")
    assert "via" not in text


def test_unknown_via_can_be_sent_again(ask, monkeypatch):
    monkeypatch.setattr(
        Stations, "find", lambda self, n, mode="any": None if n == "Atlantis" else Place((n,))
    )
    session = Session()
    text = ask([with_change(13)], FakeBuses(), session, via="Atlantis")
    assert "“Atlantis” to go through" in text
    assert (session.question.origin, session.question.via) == ("Kanjur Marg", None)


def test_via_is_remembered_for_the_same_trip_only():
    def after(**changes) -> str | None:
        session = Session()
        session.add(question(), NOW)
        blank = {"origin": None, "destination": None, "follow_up": True}
        session.add(question(**blank | {"via": "Thane"}), NOW)
        return session.add(question(**blank | changes), NOW).via

    assert after(time={"type": "later", "value": None}) == "Thane"
    assert after(mode="train") == "Thane"
    assert after(origin="Andheri", destination="Kanjur Marg") == "Thane"  # the way back
    assert after(via="Dadar") == "Dadar"
    assert after(destination="Panvel") is None


def test_a_landmark_uses_the_nearest_station_and_leaves_time_to_reach_it(ask):
    # 3.2 km needs 25 minutes, so the 14:13 can't be caught
    text = ask([with_change(13), with_change(30)], FakeBuses(), origin="Powai")
    # They set off from Powai, not from the station
    assert text.startswith(
        "🚆🚇 Powai → Andheri\nLeave 2:05 PM, reach 2:58 PM\n53 min · 1 change\n\n"
        "1. 🛺 Take an auto or taxi\nto Kanjur Marg station\n3 km, about 25 min\n\n"
        "2. 🚆 Take the 2:30 Thane local"
    )
    assert "2:13" not in text
    assert "Fastest" not in text  # the ride to the station is only an estimate


def test_going_to_a_landmark(ask):
    text = ask([with_change(13)], FakeBuses(), origin="Andheri", destination="Powai")
    assert text.startswith("🚆🚇 Kanjur Marg → Powai\nLeave 2:13 PM, reach 3:06 PM\n")
    assert "\n\n3. 🛺 Take an auto or taxi to Powai\n3 km, about 25 min\n\n" in text


def test_no_trip_to_a_landmark_is_called_direct(ask):
    direct = trip(ride(TRAIN, "Kanjur Marg", "Andheri", 13, 39))
    text = ask([direct], FakeBuses(), origin="Andheri", destination="Powai")
    assert "reach 3:04 PM\n51 min\n\n1. 🚆 Take the 2:13" in text
    assert "Get off at Andheri at 2:39" in text  # it isn't the end of the trip


def test_the_way_back_from_a_landmark_waits_until_they_are_there(ask):
    session = Session()
    ask([with_change(13)], FakeBuses(), session, origin="Andheri", destination="Powai")
    assert session.arrives == at(41 + 25)
    ask([with_change(30)], FakeBuses(), session, origin="Powai")
    assert session.arrives == at(58)  # the auto is before the train here


def test_arriving_at_a_landmark_by_a_time(ask):
    # 25 minutes from the station: getting there at 15:00 is in time for 15:30, 15:10 is not
    time = {"type": "arrive_by", "value": "15:30"}
    found = [with_change(32), with_change(42)]
    text = ask(found, FakeBuses(), origin="Andheri", destination="Powai", time=time)
    assert "Leave 2:32 PM, reach 3:25 PM" in text and "2:42" not in text


def test_a_quicker_bus_to_the_landmark_itself_is_the_answer(ask):
    session = Session()
    slow, quick = bus(5, 100), bus(5, 30)
    trip_there = {"origin": "Andheri", "destination": "Powai"}
    assert "Bus" not in ask([with_change(13)], FakeBuses([slow]), **trip_there)
    assert "Bus 332" in ask([with_change(13)], FakeBuses([quick]), session, **trip_there)
    # They can still ask for the trains
    pressed = session.press("train")
    text = plain(asyncio.run(orchestrator.answer(pressed, Stations(), session, NOW)))
    assert "Leave 2:13 PM" in text


def test_places_beside_the_same_station_need_no_train(ask):
    text = ask([], FakeBuses(), origin="Powai", destination="Vikhroli")
    assert "Powai and Vikhroli are close together" in text
    session = Session()
    beside = {"origin": "Powai", "destination": "Vikhroli"}
    assert "Bus 332" in ask([], FakeBuses([bus(5, 30)]), session, **beside)
    assert "train" not in session.buttons


def test_no_walk_to_another_station_on_the_way_to_a_landmark(ask):
    walk_on = replace(with_change(13), walk_after=14)
    text = ask([walk_on, with_change(18)], FakeBuses(), origin="Andheri", destination="Powai")
    assert "2:13" not in text and "Leave 2:18 PM" in text


def test_the_station_nearer_to_the_landmark_can_win(ask, monkeypatch):
    monkeypatch.setattr(Stations, "road_km", lambda self, spot, stop: 1 if stop == "Near" else 4)
    far, near = (
        replace(with_change(13), destination="Far"),
        replace(with_change(15), destination="Near"),
    )
    text = ask([far, near], FakeBuses(), origin="Andheri", destination="Powai")
    assert "Leave 2:15 PM" in text and "Walk 15 min to Powai" in text


def test_next_train_from_a_landmark(ask, monkeypatch):
    asked = []

    async def departures(stops, when, count):
        asked.append((stops, f"{when:%H:%M}"))
        return [otp.Departure((None, "Central line"), "Thane", at(30))]

    monkeypatch.setattr(otp, "departures", departures)
    text = ask(
        [], FakeBuses(), origin="Powai", destination=None, mode="train", intent="next_arrival"
    )
    assert text.startswith(
        "🚆 Next trains from Kanjur Marg\n📍 Kanjur Marg is 3 km from Powai. "
        "Allow about 25 min by auto or taxi.\n\n2:30 Thane local"
    )
    assert asked[-1] == (("Kanjur Marg",), "14:25")  # not Vikhroli's trains too


def test_a_late_train_is_paired_with_the_next_one_it_can_catch(ask):
    found = [with_change(13), with_change(33)]
    text = ask(found, FakeBuses(), delay=15)
    # Gets to Ghatkopar at 14:35, so it takes the train that the 14:33 was meant for
    assert "Leave 2:28 PM, reach 3:01 PM" in text
    assert "may miss" not in text


def test_via_leaves_out_trips_that_miss_their_change(ask):
    text = ask([via_thane(10)], FakeBuses(), through=[via_thane(10)], via="Thane", delay=20)
    assert text.startswith(plain(render.say("no_via", "en", x="Thane")))


def test_via_can_be_the_fastest_even_if_the_first_search_missed_it(ask):
    text = ask([with_change(30)], FakeBuses(), through=[via_thane(5)], via="Thane")
    assert text.startswith(plain(render.say("via_best", "en", x="Thane")))
