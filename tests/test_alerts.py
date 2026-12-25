import asyncio
import time
from datetime import datetime, timedelta

import httpx
import pytest

from app import orchestrator, reminding
from app.replies import render
from app.replies.markup import plain
from app.replies.render import TEXT, say
from app.sessions.reminders import Leaving, Reminder, reminders
from app.sessions.store import Session
from app.stops.resolver import Place
from app.transit import otp
from app.transit.alerts import Alerts, alerts, lines_in
from app.transit.metro import metro
from app.transit.otp import IST, Departure, Journey, Ride
from app.understanding.schema import Query

NOW = datetime.now(IST).replace(hour=14, minute=0, second=0, microsecond=0)


def at(minutes: float) -> datetime:
    return NOW + timedelta(minutes=minutes)


def seconds(when: datetime) -> str:
    return str(int(when.timestamp()))


def entity(effect="NO_SERVICE", about=({"routeId": "l3"},), start=-60, end=180, **more) -> dict:
    """As the feed has it, copied from a real one for Chennai."""
    period = {"start": seconds(at(start)), "end": seconds(at(end))}
    words = {"translation": [{"text": "Service suspended due to a <snag>.", "language": "en"}]}
    post = {"translation": [{"text": "https://x.com/MumbaiMetro3/status/123", "language": "en"}]}
    return {
        "id": "mumbai-1",
        "alert": {
            "activePeriod": [period],
            "informedEntity": list(about),
            "effect": effect,
            "headerText": words,
            "url": post,
        }
        | more,
    }


class Stations:
    pin = None

    def __init__(self):
        self.names = {f"metro:{x}": {"en": x} for x in ("bkc", "worli", "airport", "saki")}

    def find(self, name, mode="any"):
        return Place((f"metro:{name}",)) if f"metro:{name}" in self.names else None

    def near(self, name, mode="any"):
        return None

    def spot(self, name):
        return None

    def name(self, stop, language):
        return stop.split(":")[1]

    def translate(self, name, language):
        return name


@pytest.fixture
def feed(monkeypatch):
    """What the feed says, and the lines that the planner was told to leave out."""
    monkeypatch.setattr(metro, "_lines", {"metro:bkc": ("3",), "metro:saki": ("1",)})
    monkeypatch.setattr(metro, "routes", {"l1": ("1", "mmopl"), "l3": ("3", "mmrcl")})
    monkeypatch.setattr(metro, "every", lambda ride: None)
    asked = []

    def ride(line, to, leaves) -> Ride:
        stop = "metro:bkc" if line else "rail:bkc"
        mode = "SUBWAY" if line else "RAIL"
        long = None if line else "Central line"
        return Ride(mode, (line, long), to, "bkc", to, at(leaves), at(leaves + 20), stop=stop)

    async def journeys(origins, destinations, when, mode, *args, without=(), **kwargs):
        asked.append((mode, without))
        to = destinations[0].split(":")[1]
        rides = [ride("3", to, 10), ride("1", to, 15)]
        rides = [r for r in rides if f"metro:l{r.line[0]}" not in without]
        rides += [ride(None, to, 30)] if mode == "any" else []
        return [
            Journey(r.departs, r.arrives, (r,), "metro:bkc", destinations[0], 0, 0) for r in rides
        ]

    async def departures(stops, when, count):
        return [
            Departure((line, None), "worli", at(n), None, "metro:bkc")
            for n, line in ((5, "3"), (9, "1"))
        ]

    monkeypatch.setattr(otp, "journeys", journeys)
    monkeypatch.setattr(otp, "departures", departures)

    def fill(*entities, age=0, status=200):
        body = {"header": {"timestamp": str(int(time.time() - age))}, "entity": list(entities)}
        respond = httpx.MockTransport(lambda request: httpx.Response(status, json=body))
        monkeypatch.setattr(alerts, "_fetch", Alerts(respond)._fetch)
        monkeypatch.setattr(alerts, "_fetched", float("-inf"))

    fill.asked = asked
    return fill


def ask(origin=None, destination=None, intent="service_alert", session=None, **changes) -> str:
    fields = {
        "heard": None,
        "language": "en",
        "intent": intent,
        "origin": origin,
        "destination": destination,
        "via": None,
        "mode": "metro",
        "route": None,
        "time": {"type": "now", "value": None},
        "follow_up": False,
    }
    query = Query(**fields | changes)
    return plain(asyncio.run(orchestrator.answer(query, Stations(), session or Session(), NOW)))


CLOSED = "⛔ Metro line 3: not running"
AT_BKC = ({"routeId": "l3"}, {"routeId": "l3", "stopId": "bkc"})


def test_a_closed_line(feed):
    feed(entity())
    assert ask(route="3") == (
        f"{CLOSED}\nService suspended due to a <snag>.\nTheir post · via reclaim.city"
    )
    assert "Metro line 1" in ask(route="1") and CLOSED not in ask(route="1")


def test_nothing_announced_is_not_called_normal(feed):
    feed()
    text = ask()
    assert text.startswith(plain(say("no_alerts_all", "en")))
    assert "I may not get every notice" in text and "normal" not in text


@pytest.mark.parametrize("broken", [{"age": 3600}, {"status": 500}])
def test_an_old_or_broken_feed_is_not_no_alerts(feed, broken):
    feed(entity(), **broken)
    assert ask().startswith(plain(say("alerts_down", "en")))
    # A trip goes on without it
    assert "Take the 2:10 metro\nLine 3" in ask("bkc", "worli", "next_arrival")


def test_one_unreadable_alert_does_not_hide_the_others(feed):
    feed({"id": "x"}, {"alert": None}, entity())
    assert CLOSED in ask()


def test_a_trip_goes_round_a_closed_line(feed):
    feed(entity())
    text = ask("bkc", "worli", "plan_trip", mode="any")
    assert text.startswith(f"{CLOSED}\nTheir post · via reclaim.city\n\n")
    assert "2:15" in text and "2:10" not in text
    assert ("any", ("metro:l3",)) in feed.asked


def test_if_the_metro_they_asked_for_is_closed_it_offers_a_train(feed):
    both = entity(about=({"routeId": "l3"}, {"routeId": "l1"}))
    feed(both)
    text = ask("bkc", "worli", "next_arrival")
    assert "not running" in text and "🚆 Take the 2:30 worli local\nCentral line" in text


def test_no_extra_requests_without_a_closure(feed):
    feed(entity("SIGNIFICANT_DELAYS"))
    ask("bkc", "worli", "plan_trip", mode="any")
    assert not [without for _, without in feed.asked if without]


def test_delays_are_a_warning_only(feed):
    feed(entity("SIGNIFICANT_DELAYS"))
    text = ask("bkc", "worli", "next_arrival")
    assert "🔴 Metro line 3: delays\nService suspended" in text and "2:10" in text


def test_one_closed_station_is_not_a_closed_line(feed):
    """The line is listed too, which must not be read as all of it."""
    feed(entity(about=AT_BKC))
    assert "⛔ Metro line 3: bkc closed" in ask()
    assert "2:10" not in ask("bkc", "worli", "next_arrival")
    feed(entity(about=({"routeId": "l3"}, {"routeId": "l3", "stopId": "airport"})))
    text = ask("bkc", "worli", "next_arrival")
    assert "airport closed" in text and "2:10" in text


def test_the_end_of_the_trip_can_be_closed(feed):
    feed(entity(about=({"stopId": "worli", "routeId": "l3"},)))
    assert "2:10" not in ask("bkc", "worli", "next_arrival")


def test_asking_about_one_station(feed):
    feed(entity(about=AT_BKC))
    assert "bkc closed" in ask("bkc")
    assert plain(say("no_alerts", "en", x="saki")) in ask("saki")


def test_a_closure_on_another_day(feed):
    feed(entity(start=1440, end=1560))
    assert "Metro line 3: not running (from 2:00 PM tomorrow)" in " ".join(ask().split())
    assert "not running" not in ask("bkc", "worli", "next_arrival")
    feed(entity(start=3 * 1440, end=3 * 1440 + 60))
    assert f"(from {at(3 * 1440):%d/%m}, 2:00 PM)" in ask()


def test_impact_comes_before_when_it_was_posted(feed):
    later = [{"start": seconds(at(1440)), "end": seconds(at(1560))}]
    feed(entity(impactPeriod=later))
    assert "not running" not in ask("bkc", "worli", "next_arrival")


def test_what_is_over_is_not_shown(feed):
    feed(entity(start=-120, end=-60))
    assert ask().startswith(plain(say("no_alerts_all", "en")))


def test_the_all_clear(feed):
    feed(entity("NO_EFFECT"))
    assert "✅ Metro line 3: running normally again" in ask()
    assert "again" not in ask("bkc", "worli", "next_arrival")


def test_a_line_we_do_not_know_closes_nothing(feed):
    feed(entity(about=({"routeId": "l4"},)))
    assert "Metro: not running" in ask()
    assert "not running" not in ask("bkc", "worli", "next_arrival")


def test_the_whole_operator(feed):
    feed(entity(about=({"agencyId": "mmrcl"},)))
    assert CLOSED in ask()


def test_a_station_board(feed):
    feed(entity())
    text = ask("bkc", intent="next_arrival")
    assert CLOSED in text and "2:09" in text and "2:05" not in text


def test_only_links_to_x_are_kept(feed):
    bad = {"translation": [{"text": 'https://evil.example/"><b>', "language": "en"}]}
    feed(entity(url=bad))
    assert "Their post" not in ask()


def test_trains_and_buses_have_no_notices(feed):
    feed(entity())
    assert ask(mode="train") == plain(say("ask_trip", "en"))
    assert ask("सेंट्रल लाइन", mode="train", language="hi") == plain(say("ask_trip", "hi"))
    text = ask(mode="any")
    assert CLOSED in text and plain(say("ask_trip", "en")) in text


def test_is_my_train_late(feed):
    feed()
    assert "2:10" in ask("bkc", "worli", mode="any")
    session = Session()
    ask("bkc", "worli", "next_arrival", session)
    text = ask(session=session, follow_up=True, mode="any")
    assert "2:10" in text and plain(say("no_notices_short", "en")) in text


@pytest.mark.parametrize("language", TEXT)
@pytest.mark.parametrize("effect", ["NO_SERVICE", "SIGNIFICANT_DELAYS", "DETOUR", "NO_EFFECT", "?"])
def test_every_language(feed, language, effect):
    feed(entity(effect))
    assert "\nService suspended" in ask(language=language)
    feed()
    assert "3" in ask(language=language, route="3")


def test_a_line_without_notices(feed):
    feed()
    assert ask(route="Navi Mumbai Metro") == plain(say("no_source", "en", x="Navi Mumbai Metro"))


@pytest.mark.parametrize(
    "text, lines",
    [
        ("Metro 3", ("3",)),
        ("मेट्रो ३", ("3",)),
        ("aqua line", ("3",)),
        ("line 2A", ("2A",)),
        ("मेट्रो 2", ("2A", "2B")),
        ("Metro 9", ("7",)),
        ("Monorail", ("M",)),
        ("Sector 7", ()),
        ("Airoli", ()),
        ("Redfort", ()),
        ("BKC metro station", ()),
        (None, ()),
    ],
)
def test_names_of_lines(text, lines):
    assert lines_in(text) == lines


@pytest.mark.parametrize(
    "effect, starts", [("NO_SERVICE", "⛔ Metro line 3"), ("SIGNIFICANT_DELAYS", "⏰ Leaves in 10")]
)
def test_a_reminder_checks_for_closures(feed, effect, starts):
    feed(entity(effect))
    what = Leaving(
        "metro", "Metro line 3", "worli", "bkc", at(20), at(20), stop="metro:bkc", route="3"
    )
    reminders.add(Reminder(42, "en", at(10), 10, what))
    [(_, text)] = asyncio.run(reminding.due(at(10)))
    assert plain(text).startswith(starts)
    assert "Metro line 3:" in plain(text)


def test_a_metro_reminder_knows_its_line():
    train = Departure(("3", None), "worli", at(20), None, "metro:bkc")
    assert render.leaving(train, at(20), Stations(), "en").route == "3"
