import asyncio
import csv
import io
import zipfile
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from app import orchestrator
from app.replies.render import TEXT
from app.stops.resolver import Stations
from app.transit import otp
from app.transit.otp import IST, Departure, Journey, PlannerDown, Ride
from app.understanding.schema import Query

NOW = datetime(2026, 12, 24, 14, 0, tzinfo=IST)
RAIL = {
    "KJRD": ("Kanjur Marg", "कांजुर मार्ग", "कांजूर मार्ग"),
    "KYN": ("Kalyan Junction", "कल्याण जंक्शन", "कल्याण जंक्शन"),
    "KLVA": ("Kalwa", "कलवा", "कळवा"),
    "DR": ("Dadar", "दादर", "दादर"),
    "DDR": ("Dadar", "दादर", "दादर"),
    "KHAR": ("Khar Road", "खार रोड", "खार रोड"),
    "KHAG": ("Kharghar", "खारघर", "खारघर"),
}
METRO = {
    "versova": ("Versova", "वर्सोवा", "वर्सोवा"),
    "airport_road": ("Airport Road", "एयरपोर्ट रोड", "एअरपोर्ट रोड"),
    "csmia_t2": ("Airport Terminal 2", "हवाई अड्डा टर्मिनल 2", "विमानतळ टर्मिनल २"),
}


@pytest.fixture(scope="module")
def stations(tmp_path_factory) -> Stations:
    raw = tmp_path_factory.mktemp("raw")
    for feed, stops in (("rail", RAIL), ("metro", METRO)):
        folder = raw / "2026-12-24" / feed
        folder.mkdir(parents=True)
        with zipfile.ZipFile(folder / f"{feed}.gtfs.zip", "w") as z:
            z.writestr(
                "stops.txt", table([{"stop_id": i, "stop_name": n[0]} for i, n in stops.items()])
            )
            z.writestr(
                "translations.txt",
                table(
                    [
                        {
                            "table_name": "stops",
                            "record_id": i,
                            "language": lang,
                            "translation": text,
                        }
                        for i, n in stops.items()
                        for lang, text in (("hi", n[1]), ("mr", n[2]))
                    ]
                ),
            )
    return Stations(raw)


def table(rows: list[dict]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, rows[0])
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


@pytest.mark.parametrize(
    "said, stops",
    [
        ("Kanjurmarg", ("rail:KJRD",)),
        ("kanjur marg station", ("rail:KJRD",)),
        ("kalyan", ("rail:KYN",)),
        ("Kalyaan", ("rail:KYN",)),
        ("कळवा", ("rail:KLVA",)),
        ("Dadar", ("rail:DR", "rail:DDR")),
        ("Khar", ("rail:KHAR",)),
        ("Kharghar", ("rail:KHAG",)),
        ("Airport T2", ("metro:csmia_t2",)),
        ("airport", ("metro:csmia_t2",)),
    ],
)
def test_names_find_the_right_station(stations, said, stops):
    assert stations.find(said).stops == stops


def test_unknown_places_are_not_guessed(stations):
    assert stations.find("Pune") is None


def query(origin="Kanjurmarg", destination="kalyan", **changes) -> Query:
    fields = {
        "heard": None,
        "language": "en",
        "intent": "next_arrival",
        "origin": origin,
        "destination": destination,
        "mode": "train",
        "route": None,
        "time": {"type": "now", "value": None},
        "follow_up": False,
    }
    return Query(**fields | changes)


def journey(leaves: int, arrives: int, rides: int = 1, walk_after: int = 0) -> Journey:
    """Minutes from NOW."""
    start, end = NOW + timedelta(minutes=leaves), NOW + timedelta(minutes=arrives)
    ride = Ride(
        "RAIL",
        (None, "Central line"),
        "Kalyan Junction",
        "Kanjur Marg",
        "Kalyan Junction",
        start,
        end,
    )
    return Journey(start, end, (ride,) * rides, "rail:KJRD", "rail:KYN", 0, walk_after)


def reply(monkeypatch, stations, asked: Query, found=(), error=None) -> str:
    async def fake(*args, **kwargs):
        if error:
            raise error
        return list(found)

    monkeypatch.setattr(otp, "journeys", fake)
    monkeypatch.setattr(otp, "departures", fake)
    return asyncio.run(orchestrator.answer(asked, stations, NOW))


def test_next_train(monkeypatch, stations):
    found = [journey(23, 70), journey(20, 75), journey(27, 74, rides=2), journey(31, 78)]
    assert reply(monkeypatch, stations, query(), found) == (
        "Kanjur Marg to Kalyan Junction\n\n"
        "14:23 → 15:10\nCentral line, towards Kalyan Junction\n\n"
        "14:31 → 15:18\nCentral line, towards Kalyan Junction\n\n"
        "As per timetable, not live."
    )


def test_marathi_reply_uses_marathi_names(monkeypatch, stations):
    text = reply(monkeypatch, stations, query(language="mr"), [journey(23, 70)])
    assert text.startswith("कांजूर मार्ग ते कल्याण जंक्शन")
    assert "मध्य मार्ग, दिशा: कल्याण जंक्शन" in text


def test_long_walks_are_shown(monkeypatch, stations):
    text = reply(monkeypatch, stations, query(), [journey(23, 70, walk_after=14)])
    assert "Walk 14 min to Kalyan Junction" in text


def test_arrival_time_includes_the_walk(monkeypatch, stations):
    late = replace(journey(23, 70, walk_after=14), ends=NOW + timedelta(minutes=84))
    assert "14:23 → 15:24" in reply(monkeypatch, stations, query(), [late])


def test_board_leaves_out_trains_that_end_here(monkeypatch, stations):
    found = [
        Departure((None, "Western line"), towards, NOW + timedelta(minutes=5))
        for towards in ("Dadar", "Kalwa")
    ]
    text = reply(monkeypatch, stations, query("Dadar", None), found)
    assert "towards Kalwa" in text
    assert "towards Dadar" not in text


@pytest.mark.parametrize(
    "asked, key",
    [
        (query(mode="bus"), "no_bus"),
        (query(origin=None), "ask_origin"),
        (query(destination=None, intent="plan_trip"), "ask_destination"),
        (query(destination="Kanjur Marg"), "same"),
        (query(intent="out_of_scope"), "off_topic"),
        (query(intent="set_reminder"), "not_yet"),
        (query(), "no_route"),
    ],
)
def test_questions_without_times(monkeypatch, stations, asked, key):
    assert reply(monkeypatch, stations, asked) == TEXT["en"][key]


def test_planner_down(monkeypatch, stations):
    assert reply(monkeypatch, stations, query(), error=PlannerDown("x")) == TEXT["en"]["down"]


def test_a_time_that_has_passed_means_tomorrow():
    asked = query(time={"type": "depart_at", "value": "09:00"}).time
    assert orchestrator.start_time(asked, NOW) == datetime(2026, 12, 25, 9, 0, tzinfo=IST)


def test_every_language_has_every_reply():
    assert TEXT["en"].keys() == TEXT["hi"].keys() == TEXT["mr"].keys()
