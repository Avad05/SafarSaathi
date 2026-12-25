import asyncio
import csv
import io
import time
import zipfile
from datetime import datetime, timedelta

import httpx
import pytest
from google.transit import gtfs_realtime_pb2

from app import orchestrator
from app.replies.markup import plain
from app.replies.render import bus_stop, say
from app.sessions.store import Session
from app.stops.bus_names import BusNames
from app.stops.resolver import Stations
from app.transit import buses as module
from app.transit.buses import Buses, NoBusData
from app.transit.otp import IST
from app.understanding.schema import Query
from pipeline.build_buses import build

NOW = datetime(2026, 12, 24, 14, 0, tzinfo=IST)
# About 1.1 km apart, going north
STOPS = {
    "k": ("Kurla Station (W)", 19.00),
    "ke": ("Kurla Bus Station (E)", 19.001),
    "m": ("Income Tax Office (Bkc)", 19.01),
    "j": ("Juhu Beach", 19.05),
}
# Trip -> route, and the time at each stop. The timetable is far too fast, as the real one is.
TRIPS = {
    "t1": ("332 AS", {"k": "13:50:00", "m": "13:51:00", "j": "13:53:00"}),
    "t2": ("332 AS", {"k": "14:10:00", "m": "14:11:00", "j": "14:13:00"}),
    "t3": ("310", {"k": "14:05:00", "m": "14:06:00"}),
    "back": ("332 AS", {"j": "14:20:00", "m": "14:22:00", "k": "14:23:00"}),
    "tomorrow": ("310", {"k": "06:00:00", "m": "06:01:00"}),
}


def zipped(path, **tables) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for name, rows in tables.items():
            out = io.StringIO()
            writer = csv.DictWriter(out, rows[0])
            writer.writeheader()
            writer.writerows(rows)
            z.writestr(f"{name}.txt", out.getvalue())


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    raw = tmp_path_factory.mktemp("raw")
    day = raw / "2026-12-24"
    zipped(
        day / "bus/bus.gtfs.zip",
        stops=[
            {"stop_id": i, "stop_name": n, "stop_lat": lat, "stop_lon": 72.88}
            for i, (n, lat) in STOPS.items()
        ],
        routes=[{"route_id": r, "route_short_name": r} for r, _ in TRIPS.values()],
        trips=[
            {"trip_id": t, "route_id": r, "trip_headsign": STOPS[list(at)[-1]][0]}
            for t, (r, at) in TRIPS.items()
        ],
        stop_times=[
            {"trip_id": t, "stop_sequence": n, "stop_id": s, "departure_time": when}
            for t, (_, at) in TRIPS.items()
            for n, (s, when) in enumerate(at.items())
        ],
        calendar=[{"service_id": "all", "end_date": "20270215"}],
    )
    for feed, stop, name in (("rail", "CLA", "Kurla"), ("metro", "far", "Versova")):
        zipped(
            day / feed / f"{feed}.gtfs.zip",
            stops=[
                {
                    "stop_id": stop,
                    "stop_name": name,
                    "stop_lat": 19.0 if feed == "rail" else 19.2,
                    "stop_lon": 72.88,
                }
            ],
            translations=[
                {
                    "table_name": "stops",
                    "record_id": stop,
                    "language": "mr",
                    "translation": "कुर्ला" if feed == "rail" else "वर्सोवा",
                }
            ],
        )
    build(day, raw / "buses.sqlite")
    return raw


@pytest.fixture
def ask(data, monkeypatch):
    """Ask questions in one chat. `live` maps trip -> stop -> minutes from NOW."""
    session = Session()

    def send(*questions: Query, live: dict | None = None, age: int = 5, now=NOW) -> list[str]:
        feed = gtfs_realtime_pb2.FeedMessage()
        feed.header.gtfs_realtime_version = "2.0"
        feed.header.timestamp = int(time.time()) - age
        for trip, stops in (live or {}).items():
            update = feed.entity.add(id=trip).trip_update
            update.trip.trip_id = trip
            for stop, minutes in stops.items():
                at = int((NOW + timedelta(minutes=minutes)).timestamp())
                update.stop_time_update.add(stop_id=stop).arrival.time = at
        respond = httpx.MockTransport(
            lambda _: httpx.Response(200, content=feed.SerializeToString())
        )
        monkeypatch.setattr(orchestrator, "buses", Buses(data / "buses.sqlite", respond))
        stations = Stations(data)
        return [
            plain(asyncio.run(orchestrator.answer(q, stations, session, now))) for q in questions
        ]

    return send


def said(origin=None, destination=None, mode="bus", **changes) -> Query:
    fields = {
        "heard": None,
        "language": "en",
        "intent": "next_arrival",
        "origin": origin,
        "destination": destination,
        "mode": mode,
        "route": None,
        "via": None,
        "time": {"type": "now", "value": None},
        "follow_up": False,
    }
    return Query(**fields | changes)


def test_travel_time_comes_from_distance_not_the_timetable(ask):
    [text] = ask(said("Kurla", "Juhu Beach"))
    assert text == (
        "🚌 Kurla → Juhu Beach\nFrom Kurla Station (W)\n\n"
        "Bus 332 AS → Juhu Beach · about 22 min\n2:10\n\n" + plain(say("bus_timetable", "en"))
    )


def test_a_stop_that_all_buses_leave_from_is_named_once(ask):
    [text] = ask(said("Kurla", "BKC"))
    assert text.startswith(
        "🚌 Kurla → BKC\nFrom Kurla Station (W)\n\nBus 310 → Income Tax Office (BKC)\n"
    )
    assert "\n\nBus 332 AS → Income Tax Office (BKC)\n" in text
    assert text.count("Kurla Station") == 1


@pytest.mark.parametrize(
    "feed, shown",
    [
        ("Hiranandani; Powai", "Hiranandani, Powai"),
        ("Dr.Ambedkar Udyan", "Dr. Ambedkar Udyan"),
        ("I.I.T. Market", "I.I.T. Market"),
        ("14Th Road (Bkc)", "14th Road (BKC)"),
        ("Thane Station", "Thane Station"),
        ("Chhatrapati Shivaji Maharaj Terminus (Gpo)", "CSMT (GPO)"),
    ],
)
def test_names_of_stops_are_tidied(feed, shown):
    assert bus_stop(feed) == shown


def test_live_time_replaces_the_timetable(ask):
    [text] = ask(said("Kurla", "Juhu Beach"), live={"t2": {"k": 16, "j": 41}})
    assert "about 25 min\n2:16 🟢 live\n\n" in text
    assert text.endswith(plain(say("bus_live", "en")))


def test_a_late_bus_is_still_offered_and_one_that_has_passed_is_not(ask):
    [text] = ask(said("Kurla", "Juhu Beach"), live={"t1": {"k": 3}, "t2": {"m": 1}})
    assert "2:03 🟢 live" in text
    assert "2:10" not in text


def test_old_live_data_is_not_called_live(ask):
    [text] = ask(said("Kurla", "Juhu Beach"), live={"t2": {"k": 16}}, age=300)
    assert "🟢" not in text
    assert "2:10" in text


def test_route_number_at_a_stop(ask):
    [text] = ask(said("Kurla", mode="any", route="332"))
    assert text.startswith("🚌 Buses from Kurla")
    assert "Bus 332 AS" in text
    assert "310" not in text


def test_buses_follow_a_place_that_is_only_a_bus_stop(ask):
    [text] = ask(said("Kurla", "Juhu Beach", mode="any"))
    assert "Bus 332 AS" in text


def test_follow_ups_by_bus(ask):
    first, later, back = ask(
        said("Kurla", route="332"),
        said(follow_up=True, mode="any", time={"type": "later", "value": None}),
        said("Juhu Beach", "Kurla"),
    )
    assert "2:10" in first
    assert later == plain(say("no_buses", "en"))  # still the 332, not every bus
    assert "2:20" in back


def test_the_way_back_by_bus_starts_after_arriving(ask):
    _, back = ask(said("Kurla", "Juhu Beach"), said("Juhu Beach", "Kurla", follow_up=True))
    # Arrives at 14:32, after the only bus back
    assert back == plain(say("no_direct_bus", "en"))


def test_arrive_by(ask):
    by = {"type": "arrive_by", "value": "14:20"}
    [text] = ask(said("Kurla", "BKC", time=by))
    assert "2:05" in text
    [text] = ask(said("Kurla", "Juhu Beach", time=by))
    assert text == plain(say("no_direct_bus", "en"))


def test_tomorrow_morning(ask):
    [text] = ask(said("Kurla", "BKC", time={"type": "depart_at", "value": "05:30"}))
    assert text.startswith("🚌 Kurla → BKC (tomorrow)")
    assert "6:00 AM" in text


def test_unknown_stop_can_be_corrected(ask):
    first, second = ask(said("Kurla", "Atlantis"), said(destination="Juhu Beach", follow_up=True))
    assert "Atlantis" in first
    assert "2:10" in second


def test_expired_timetable(ask):
    [text] = ask(said("Kurla", "Juhu Beach"), now=NOW + timedelta(days=60))
    assert text == plain(say("no_bus", "en"))


def test_missing_timetable(tmp_path):
    with pytest.raises(NoBusData):
        Buses(tmp_path / "none.sqlite").find("Kurla", None)


def test_live_feed_failure_leaves_the_timetable(data):
    def fail(request):
        raise httpx.ConnectError("no network")

    buses = Buses(data / "buses.sqlite", httpx.MockTransport(fail))
    kurla, juhu = (buses.find(name, Stations(data)) for name in ("Kurla", "Juhu Beach"))
    found = asyncio.run(buses.next(kurla, juhu, None, NOW, NOW))
    assert [bus.live for bus in found] == [False]
    assert module.SPEED_KMH < 25


NAMES = [
    "Juhu Beach", "Colaba Bus Station", "Cricket Club Of India", "Gate Way Of India", "Kurla Depot",
    "Lokmanya Tilak Hospital (Sion)", "Vatsalabai Desai Chowk (Haji Ali)", "Hiranandani; Powai",
    "Acharya Atre Chowk (Worli Naka)", "Kala Nagar (Bandra-E)", "I.I.T.Main Gate (Powai)",
]  # fmt: skip


@pytest.mark.parametrize(
    "asked, name",
    [
        ("juhu beach", "Juhu Beach"),
        ("जुहू बीच", "Juhu Beach"),
        ("कुलाबा", "Colaba Bus Station"),
        ("गेटवे ऑफ इंडिया", "Gate Way Of India"),
        ("Gateway of India", "Gate Way Of India"),
        ("कुर्ला डेपो", "Kurla Depot"),
        ("Sion hospital", "Lokmanya Tilak Hospital (Sion)"),
        ("सायन हॉस्पिटल", "Lokmanya Tilak Hospital (Sion)"),
        ("हाजी अली", "Vatsalabai Desai Chowk (Haji Ali)"),
        ("पवई", "Hiranandani; Powai"),
        ("वरळी नाका", "Acharya Atre Chowk (Worli Naka)"),
        ("Kalanagar", "Kala Nagar (Bandra-E)"),
        ("IIT Powai", "I.I.T.Main Gate (Powai)"),
        ("आयआयटी", "I.I.T.Main Gate (Powai)"),
        ("Pune", None),
        ("bus stop", None),
    ],
)
def test_names(asked, name):
    assert BusNames([(n, n) for n in NAMES]).find(asked) == ([name] if name else [])
