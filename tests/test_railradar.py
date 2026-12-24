import asyncio
from datetime import datetime, timedelta

import httpx

from app.transit.otp import IST, Departure
from app.transit.railradar import RailRadar

NOW = datetime(2026, 12, 24, 14, 0, tzinfo=IST)
KEY = "secret-key"


def train(number="90001", minutes=5, stop="rail:ADH") -> Departure:
    return Departure(
        (None, "Western line"), "Virar", NOW + timedelta(minutes=minutes), number, stop
    )


def board(departure="14:05") -> dict:
    return {
        "data": {
            "trains": [
                {
                    "train": {"number": "90001"},
                    "stop": {"departure": departure, "platform": "4"},
                    "live": {"type": "upcoming", "delayMinutes": 6},
                }
            ]
        }
    }


def run(trains, *responses, times=1):
    """Ask `times` times, and return the last answer with the requests that were sent."""
    sent, replies = [], list(responses)

    def respond(request):
        sent.append(request)
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def ask():
        radar = RailRadar(KEY, httpx.MockTransport(respond))
        for _ in range(times):
            found = await radar.statuses(trains, NOW)
        return found

    return asyncio.run(ask()), sent


def test_status_is_matched_by_train_number():
    found, sent = run([train(), train("90003")], httpx.Response(200, json=board()))
    assert [(t.number, s.delay, s.platform, s.live) for t, s in found.items()] == [
        ("90001", 6, "4", True)
    ]
    assert sent[0].url.path == "/v1/stations/ADH/live"


def test_same_number_at_another_time_is_ignored():
    found, _ = run([train()], httpx.Response(200, json=board("18:40")))
    assert found == {}


def test_one_request_serves_repeated_questions():
    _, sent = run([train()], httpx.Response(200, json=board()), times=5)
    assert len(sent) == 1


def test_no_request_for_metro_or_trains_hours_away():
    trains = [train(stop="metro:andheri"), train(minutes=300), train(number=None)]
    assert run(trains, httpx.Response(200, json=board())) == ({}, [])


def test_stops_asking_when_the_quota_is_used_up():
    async def ask():
        radar = RailRadar(KEY, httpx.MockTransport(respond))
        for stop in ("rail:ADH", "rail:BVI", "rail:DR"):
            assert await radar.statuses([train(stop=stop)], NOW) == {}

    sent = []

    def respond(request):
        sent.append(request)
        return httpx.Response(429, json={"success": False})

    asyncio.run(ask())
    assert len(sent) == 1


def test_failures_leave_the_timetable_answer(caplog):
    for bad in (
        httpx.ConnectError("no network"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"data": {}}),
        httpx.Response(500),
    ):
        assert run([train()], bad)[0] == {}
    assert KEY not in caplog.text
