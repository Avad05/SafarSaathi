"""Metro lines with no fixed times."""

import csv
import io
import zipfile
from datetime import datetime, timedelta

import pytest

from app import orchestrator
from app.transit.metro import Metro
from app.transit.otp import IST, Journey, Ride, _stay_on

NOON = datetime(2026, 12, 24, 12, 0, tzinfo=IST)  # a Thursday
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


@pytest.fixture
def metro(tmp_path):
    tables = {
        "routes": [{"route_id": "l3", "route_short_name": "3", "route_long_name": "Line 3"}],
        "trips": [{"trip_id": "t", "route_id": "l3", "service_id": "MF", "trip_headsign": "Aarey"}],
        "calendar": [{"service_id": "MF", **{d: str(int(d[0] != "s")) for d in DAYS}}],
        "stops": [
            {"stop_id": "dadar", "parent_station": ""},
            {"stop_id": "dadar:l3", "parent_station": "dadar"},
            {"stop_id": "aarey", "parent_station": ""},
        ],
        "stop_times": [
            {
                "trip_id": "t",
                "stop_sequence": "1",
                "stop_id": "dadar:l3",
                "departure_time": "06:10:00",
            },
            {
                "trip_id": "t",
                "stop_sequence": "2",
                "stop_id": "aarey",
                "departure_time": "06:30:00",
            },
        ],
        "frequencies": [
            {
                "trip_id": "t",
                "start_time": "06:10:00",
                "end_time": "22:30:00",
                "headway_secs": "390",
            }
        ],
    }
    path = tmp_path / "2026-12-24/metro/metro.gtfs.zip"
    path.parent.mkdir(parents=True)
    with zipfile.ZipFile(path, "w") as z:
        for name, rows in tables.items():
            out = io.StringIO()
            writer = csv.DictWriter(out, rows[0])
            writer.writeheader()
            writer.writerows(rows)
            z.writestr(f"{name}.txt", out.getvalue())
    return Metro(tmp_path)


def test_while_it_runs_there_is_a_gap_and_not_a_time(metro):
    [train] = metro.departures(("metro:dadar",), NOON)
    assert (train.every, train.towards, train.departs) == (7, "Aarey", NOON)


def test_before_it_starts_the_first_one_has_a_time(metro):
    [train] = metro.departures(("metro:dadar",), NOON.replace(hour=5))
    assert (train.every, f"{train.departs:%H:%M}") == (None, "06:10")


def test_nothing_at_night_at_the_weekend_or_at_the_last_station(metro):
    assert metro.departures(("metro:dadar",), NOON.replace(hour=23)) == []
    assert metro.departures(("metro:dadar",), NOON + timedelta(days=2)) == []
    assert metro.departures(("metro:aarey", "rail:x"), NOON) == []


def test_no_metro_file(tmp_path):
    assert Metro(tmp_path).departures(("metro:dadar",), NOON) == []


def test_the_planners_trip_for_every_minute_becomes_one(metro, monkeypatch):
    monkeypatch.setattr(orchestrator, "metro", metro)

    def trip(minutes, line=("3", "Line 3")):
        leaves = NOON + timedelta(minutes=minutes)
        reaches = leaves + timedelta(minutes=20)
        ride = Ride(
            "SUBWAY", line, "Aarey", "Dadar", "Aarey", leaves, reaches, stop="metro:dadar:l3"
        )
        return Journey(leaves, reaches, (ride,), "metro:dadar", "metro:aarey", 0, 0)

    kept = orchestrator._without_repeats([trip(-5), trip(7), trip(8), trip(9)], NOON, False)
    assert [(j.starts.minute, j.rides[0].every) for j in kept] == [(7, 7)]
    timed = [trip(7, ("1", "Line 1")), trip(14, ("1", "Line 1"))]
    assert len(orchestrator._without_repeats(timed, NOON, False)) == 2


def test_which_stations_have_gaps(metro):
    assert metro.has_gaps("metro:dadar")
    assert not metro.has_gaps("rail:DR")


def test_staying_on_the_same_metro_is_one_ride():
    def ride(line, a, b, leaves, arrives) -> Ride:
        times = (NOON + timedelta(minutes=m) for m in (leaves, arrives))
        return Ride("SUBWAY", (line, None), "Aarey", a, b, *times)

    rides = ride("3", "CSMT", "BKC", 0, 20), ride("3", "BKC", "SEEPZ", 24, 40)
    change = ride("1", "SEEPZ", "Saki Naka", 50, 55)
    trip = Journey(NOON, NOON, (*rides, change), "a", "b", 0, 0, (0, 4))
    joined = _stay_on(trip)
    assert [(r.origin, r.destination) for r in joined.rides] == [
        ("CSMT", "SEEPZ"),
        ("SEEPZ", "Saki Naka"),
    ]
    assert joined.walks == (4,)
