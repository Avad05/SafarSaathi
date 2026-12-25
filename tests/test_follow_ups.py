import asyncio
from datetime import datetime, timedelta

import pytest

from app import orchestrator
from app.replies.markup import plain
from app.replies.render import say
from app.sessions import store
from app.sessions.store import Session, Sessions
from app.stops.resolver import Place
from app.transit import otp
from app.transit.otp import IST, Departure, Journey, Ride
from app.understanding.schema import Query

NOW = datetime(2026, 12, 24, 14, 0, tzinfo=IST)


class FakeStations:
    """Knows every name except Atlantis, and uses it as the stop ID."""

    def find(self, name, mode="any"):
        return None if name == "Atlantis" else Place((f"metro:{name}",))

    def near(self, name, mode="any"):
        return None

    def name(self, stop, language):
        return stop.removeprefix("metro:")

    def translate(self, name, language):
        return name


def said(origin=None, destination=None, time="now", value=None, **changes) -> Query:
    fields = {
        "heard": None,
        "language": "en",
        "intent": "next_arrival",
        "origin": origin,
        "destination": destination,
        "mode": "any",
        "route": None,
        "via": None,
        "time": {"type": time, "value": value},
        "follow_up": True,
    }
    return Query(**fields | changes)


FIRST = said("Dadar", "Thane", mode="train", follow_up=False)


@pytest.fixture
def chat(monkeypatch):
    """Send messages to one chat. Returns the replies and what the planner was asked."""
    searches = []

    async def journeys(origins, destinations, when, mode, arrive_by=False, count=5):
        a, b = origins[0], destinations[0]
        if count == 5:  # not the look back for late trains
            searches.append((a[6:], b[6:], f"{when:%d %H:%M}", mode, arrive_by))
        found = []
        for minutes in (10, 20, 30, 40):
            leaves = when + timedelta(minutes=minutes)
            arrives = leaves + timedelta(minutes=30)
            ride = Ride("RAIL", (None, "Central line"), b[6:], a[6:], b[6:], leaves, arrives)
            found.append(Journey(leaves, arrives, (ride,), a, b, 0, 0))
        return found

    async def departures(stops, when, count):
        if count == 12:
            searches.append((stops[0][6:], None, f"{when:%d %H:%M}"))
        return [Departure((None, "Central line"), "Kasara", when + timedelta(minutes=40))]

    monkeypatch.setattr(otp, "journeys", journeys)
    monkeypatch.setattr(otp, "departures", departures)
    session = Session()

    def send(*messages, now=NOW):
        replies = [
            plain(asyncio.run(orchestrator.answer(message, FakeStations(), session, now)))
            for message in messages
        ]
        return replies, searches

    return send


def test_after_that_continues_from_the_last_train_shown(chat):
    _, searches = chat(FIRST, said(time="later"), said(time="later"))
    assert [s[2] for s in searches] == ["24 14:00", "24 14:21", "24 14:42"]
    assert {s[:2] for s in searches} == {("Dadar", "Thane")}


def test_changing_one_thing_keeps_the_rest(chat):
    _, searches = chat(
        FIRST,
        said(mode="metro"),
        said(destination="Kurla"),
        said(origin="Sion"),
        said(time="depart_at", value="18:00"),
        said(mode="train"),
    )
    assert searches[1:] == [
        ("Dadar", "Thane", "24 14:00", "metro", False),
        ("Dadar", "Kurla", "24 14:00", "metro", False),
        ("Sion", "Kurla", "24 14:00", "metro", False),
        ("Sion", "Kurla", "24 18:00", "metro", False),
        ("Sion", "Kurla", "24 18:00", "train", False),
    ]


def test_the_way_back_starts_after_arriving(chat):
    # The first train shown leaves at 14:00 and arrives at 14:30
    replies, searches = chat(FIRST, said("Thane", "Dadar"), said(mode="metro"), said(time="later"))
    assert searches[1] == ("Thane", "Dadar", "24 14:30", "train", False)
    assert "These leave after you arrive at 2:30 PM." in replies[1]
    assert searches[2] == ("Thane", "Dadar", "24 14:30", "metro", False)
    assert searches[3][2] > searches[2][2]


def test_the_way_back_after_an_arrival_time(chat):
    first = said("Dadar", "Thane", time="arrive_by", value="16:00", follow_up=False)
    _, searches = chat(first, said("Thane", "Dadar"))
    assert searches[1][4] is False
    assert searches[1][2] > "24 16:00"


def test_a_new_time_stays_on_the_same_day(chat):
    first = said("Dadar", "Thane", time="depart_at", value="09:00", follow_up=False)
    _, searches = chat(
        first, said("Thane", "Dadar"), said(time="depart_at", value="20:00"), said(mode="metro")
    )
    assert [s[2] for s in searches] == ["25 09:00", "25 09:30", "25 20:00", "25 20:00"]


def test_the_way_back_at_a_given_time(chat):
    replies, searches = chat(FIRST, said("Thane", "Dadar", time="depart_at", value="20:00"))
    assert searches[1][:3] == ("Thane", "Dadar", "24 20:00")
    assert "after you arrive" not in replies[1]


def test_repeating_the_unchanged_place_keeps_the_time(chat):
    first = FIRST.model_copy(update={"time": said(time="depart_at", value="18:00").time})
    _, searches = chat(first, said("Kurla", "Thane"))
    assert searches[1] == ("Kurla", "Thane", "24 18:00", "train", False)


def test_a_whole_trip_starts_again(chat):
    first = FIRST.model_copy(update={"time": said(time="depart_at", value="18:00").time})
    _, searches = chat(first, said("Sion", "Kurla"))
    assert searches[1] == ("Sion", "Kurla", "24 14:00", "any", False)


def test_answering_our_question(chat):
    trip = said(destination="Thane", intent="plan_trip", follow_up=False)
    replies, searches = chat(trip, said("Dadar"))
    assert replies[0] == plain(say("ask_origin", "en"))
    assert searches == [("Dadar", "Thane", "24 14:00", "any", False)]


def test_correcting_an_unknown_station(chat):
    replies, searches = chat(said("Dadar", "Atlantis", follow_up=False), said(destination="Thane"))
    assert "Atlantis" in replies[0]
    assert searches == [("Dadar", "Thane", "24 14:00", "any", False)]


def test_by_train_after_a_bus_question(chat):
    replies, searches = chat(
        said("Dadar", "Thane", mode="bus", follow_up=False), said(mode="train"), said(mode="bus")
    )
    assert replies[0] == replies[2] == plain(say("no_bus", "en"))
    assert searches == [("Dadar", "Thane", "24 14:00", "train", False)]


def test_thanks_does_not_end_the_conversation(chat):
    _, searches = chat(FIRST, said(intent="help", follow_up=False), said(time="later"))
    assert len(searches) == 2


def test_a_time_just_passed_does_not_become_tomorrow(chat):
    chat(said("Dadar", "Thane", time="depart_at", value="14:05", follow_up=False))
    _, searches = chat(said(mode="metro"), now=NOW + timedelta(minutes=8))
    assert searches[1][2] == "24 14:08"


def test_later_than_an_arrival_time(chat):
    first = said("Dadar", "Thane", time="arrive_by", value="16:00", follow_up=False)
    _, searches = chat(first, said(time="later"))
    assert [s[4] for s in searches] == [True, False]


def test_board_then_after_that(chat):
    _, searches = chat(said("Dadar", follow_up=False), said(time="later"))
    assert searches == [("Dadar", None, "24 14:00"), ("Dadar", None, "24 14:41")]


def test_follow_up_with_nothing_before_it(chat):
    replies, _ = chat(said(time="later"))
    assert replies == [plain(say("ask_origin", "en"))]


def test_a_named_train_line_is_not_a_bus(chat):
    replies, _ = chat(FIRST.model_copy(update={"route": "Central line"}))
    assert replies[0].startswith("🚆 Dadar → Thane")


def test_chats_are_separate_and_forgotten(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(store.time, "monotonic", lambda: clock[0])
    sessions = Sessions()
    sessions.get(1).question = FIRST
    assert sessions.get(2).question is None
    assert "Thane" in sessions.get(1).context()
    clock[0] += store.KEEP_SECONDS + 1
    assert sessions.get(1).question is None
