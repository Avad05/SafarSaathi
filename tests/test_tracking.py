"""Where a bus is now, in words and on a map that moves."""

import asyncio
import json
import time
from datetime import timedelta

import httpx
import pytest
from google.transit import gtfs_realtime_pb2
from test_buses import NOW, STOPS, data, said  # noqa: F401, `data` is a fixture

from app import orchestrator
from app.channels import live_map
from app.channels import telegram as channel
from app.channels.telegram import Telegram, with_buttons
from app.replies.markup import plain
from app.replies.render import TEXT, say
from app.sessions.store import Session, Sessions
from app.stops.resolver import Stations
from app.transit.buses import POSITIONS_URL, Buses


def feeds(seen: dict, live: dict):
    """`seen` maps trip -> latitude, next stop, and how many minutes ago. `live` maps trip -> stop
    -> minutes from NOW."""

    def respond(request):
        feed = gtfs_realtime_pb2.FeedMessage()
        feed.header.gtfs_realtime_version = "2.0"
        feed.header.timestamp = int(time.time())
        if str(request.url) == POSITIONS_URL:
            for trip, (lat, upcoming, ago) in seen.items():
                bus = feed.entity.add(id=trip).vehicle
                bus.trip.trip_id, bus.vehicle.id, bus.stop_id = trip, trip, upcoming
                bus.position.latitude, bus.position.longitude = lat, 72.88
                bus.timestamp = int((NOW - timedelta(minutes=ago)).timestamp())
        else:
            for trip, stops in live.items():
                update = feed.entity.add(id=trip).trip_update
                update.trip.trip_id = trip
                for stop, minutes in stops.items():
                    at = int((NOW + timedelta(minutes=minutes)).timestamp())
                    update.stop_time_update.add(stop_id=stop).arrival.time = at
        return httpx.Response(200, content=feed.SerializeToString())

    return httpx.MockTransport(respond)


# On its way from Kurla to Juhu, last seen just after Kurla
SEEN = {"t1": (19.001, "m", 3)}
LIVE = {"t1": {"m": 2, "j": 12}}


@pytest.fixture
def chat(data, monkeypatch):  # noqa: F811
    session = Session(chat=1)

    def ask(*questions, seen=SEEN, live=LIVE):
        found = Buses(data / "buses.sqlite", feeds(seen, live))
        monkeypatch.setattr(orchestrator, "buses", found)
        monkeypatch.setattr(live_map, "buses", found)
        replies = [
            asyncio.run(orchestrator.answer(q, Stations(data), session, NOW)) for q in questions
        ]
        return plain(replies[-1])

    ask.session = session
    return ask


def track(origin=None, **changes):
    return said(origin, **{"intent": "track", "route": "332", **changes})


def test_where_a_bus_is_and_when_it_comes(chat):
    text = chat(track("Juhu Beach"))
    assert "Bus 332 AS → Juhu Beach" not in text  # it ends there, so nobody waits for it
    text = chat(track("Income Tax Office"))
    assert "🚌 Bus 332 AS → Juhu Beach" in text
    assert "Last seen near Kurla Station (W)" in text
    assert "3 min ago · 1 stop away" in text
    assert "at about 2:02" in text
    assert "Live data: T1, via reclaim.city" in text  # they ask for this credit
    assert chat.session.live == [("🗺️ Follow it on the map", "t1:m")]


@pytest.mark.parametrize("language", TEXT)
def test_every_bus_of_a_route_and_then_their_stop(chat, language):
    text = chat(track(language=language))
    assert "332 AS → Juhu Beach" in text and "Kurla Station (W)" in text
    assert plain(say("ask_stop", language)) in text
    text = chat(track("Income Tax Office", route=None, follow_up=True, intent="next_arrival"))
    assert "332" in text and chat.session.live  # they told us the stop


def test_a_bus_that_was_lost_or_never_sent_anything(chat):
    old = {"t1": (19.001, "m", 25)}
    assert plain(say("bus_lost", "en")) in chat(track("Income Tax Office"), seen=old)
    assert plain(say("none_running", "en", r="332")) in chat(track(), seen={})
    assert plain(say("not_sending", "en")) in chat(track("Kurla"), seen={}, live={})


def test_only_live_buses_have_a_button(chat):
    chat(said("Income Tax Office", route="332"))
    _, buttons = with_buttons("", chat.session)
    assert buttons[0] == ("📍 Where is bus 332 AS (2:02)?", "bus:en:t1:m")
    chat(said("Income Tax Office", route="332"), live={})
    assert not chat.session.live


def test_where_is_it_now_is_about_the_bus_just_shown(chat):
    chat(said("Income Tax Office", route="332"))
    text = chat(track(route=None, mode="any", follow_up=True))
    assert "Last seen near Kurla Station (W)" in text


def test_a_number_in_marathi_digits(chat):
    assert "332 AS → Juhu Beach" in chat(track(route="३३२"))
    assert "Last seen near" in chat(track("Income Tax Office", route="३३२"))


def test_which_bus(chat):
    assert chat(track(route=None)) == plain(say("ask_route", "en"))


class Phone:
    """What Telegram is told."""

    def __init__(self):
        self.calls = []

    def telegram(self) -> Telegram:
        def respond(request):
            method = request.url.path.split("/")[-1]
            self.calls.append((method, json.loads(request.content)))
            result = {"message_id": len(self.calls)}
            return httpx.Response(200, json={"ok": True, "result": result})

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        return Telegram("1:x", client)

    @property
    def methods(self) -> list[str]:
        return [method for method, _ in self.calls]


def press(data: str) -> dict:  # noqa: F811
    message = {"message_id": 5, "chat": {"id": 42, "type": "private"}}
    return {"id": "1", "data": data, "message": message}


@pytest.fixture
def follow(data, monkeypatch):  # noqa: F811
    """Press the button, with a new position each time the map looks."""
    monkeypatch.setattr(live_map, "EVERY_SECONDS", 0)
    monkeypatch.setattr(live_map, "datetime", Clock)
    monkeypatch.setattr(live_map, "live_maps", live_map.LiveMaps())
    monkeypatch.setattr(channel, "live_maps", live_map.live_maps)

    def run(positions: list, then=None, passed=False) -> Phone:
        phone, left = Phone(), list(positions)
        found = Buses(data / "buses.sqlite")

        async def look(trip, stop, now):
            seen = left.pop(0) if left else None
            if not seen:
                return None
            found._transport = feeds({"t1": seen}, LIVE)
            found._fetched = found._looked = float("-inf")
            return await Buses.track(found, trip, stop, now)

        async def live(trip, stop):
            return passed, None

        fake = {"track": staticmethod(look), "live": staticmethod(live)}
        monkeypatch.setattr(live_map, "buses", type("", (), fake))

        async def go():
            telegram = phone.telegram()
            pressed = press("bus:en:t1:j")
            await channel.handle_press(pressed, telegram, None, Sessions())
            if then:
                await then(telegram)
            while tasks := list(channel.live_maps._running.values()):
                await asyncio.gather(*tasks, return_exceptions=True)
                await asyncio.sleep(0)

        asyncio.run(go())
        return phone

    return run


class Clock:
    @staticmethod
    def now(_zone):
        return NOW


def test_the_map_moves_with_the_bus(follow):
    phone = follow([(19.0, "m", 3), (19.01, "j", 1), (19.01, "j", 1), None, (19.02, "j", 0)])
    assert phone.methods[:3] == ["answerCallbackQuery", "sendLocation", "sendMessage"]
    assert phone.calls[1][1]["live_period"] > 0
    moved = [c for m, c in phone.calls if m == "editMessageLiveLocation"]
    assert [round(c["latitude"], 2) for c in moved] == [19.01, 19.02]  # not if it stood still
    texts = [c["text"] for m, c in phone.calls if m == "editMessageText"]
    assert "Income Tax Office" in texts[0]
    assert phone.methods[-2:] == ["stopMessageLiveLocation", "editMessageText"]


def test_it_ends_when_the_bus_has_come_or_is_lost(follow):
    phone = follow([(19.0, "m", 0), None], passed=True)
    assert "reached your stop" in phone.calls[-1][1]["text"]
    # One stop before theirs, and then gone from the feed for good
    phone = follow([(19.01, "j", 0)])
    assert "reached your stop" in phone.calls[-1][1]["text"]
    phone = follow([(19.0, "m", 0)])
    assert "isn't sending" in phone.calls[-1][1]["text"]
    assert phone.calls[-1][1]["reply_markup"] == {"inline_keyboard": []}


def test_no_map_without_a_position(follow):
    phone = follow([None])
    assert phone.methods == ["answerCallbackQuery", "sendMessage"]
    assert "isn't sending" in phone.calls[-1][1]["text"]
    assert "reached your stop" in follow([None], passed=True).calls[-1][1]["text"]


def test_stop(follow):
    async def stop(telegram):
        await asyncio.sleep(0)
        await channel.handle_press(press("stop-map:en"), telegram, None, Sessions())

    phone = follow([(19.0, "m", 3)] * 500, stop)
    assert phone.methods.count("stopMessageLiveLocation") == 1
    assert "stopped" in phone.calls[-1][1]["text"]


@pytest.mark.parametrize("strange", ["bus:", "bus:xx:<b>", "bus:en:t1", "stop-map:"])
def test_strange_buttons_do_no_harm(data, monkeypatch, strange):  # noqa: F811
    monkeypatch.setattr(live_map, "buses", Buses(data / "buses.sqlite", feeds(SEEN, LIVE)))
    phone = Phone()
    asyncio.run(channel.handle_press(press(strange), phone.telegram(), None, Sessions()))
    assert "sendLocation" not in phone.methods


def test_the_longest_button_fits():
    assert STOPS  # Telegram allows 64 bytes. The longest IDs in the feed are 19 and 12
    assert len(f"bus:en:{'x' * 19}:{'x' * 12}") <= 64
