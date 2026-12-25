import asyncio
import csv
import io
import zipfile
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from app import orchestrator
from app.replies.markup import plain
from app.replies.render import EMOJI, TEXT, say
from app.stops.resolver import CSMT, NICKNAMES, Place, Stations
from app.transit import otp
from app.transit.otp import IST, Departure, Journey, PlannerDown, Ride
from app.transit.railradar import Status
from app.understanding.schema import Query

NOW = datetime(2026, 12, 24, 14, 0, tzinfo=IST)
RAIL = {
    "KJRD": ("Kanjur Marg", "कांजुर मार्ग", "कांजूर मार्ग"),
    "KYN": ("Kalyan Junction", "कल्याण जंक्शन", "कल्याण जंक्शन"),
    "KLVA": ("Kalwa", "कलवा", "कळवा"),
    "DR": ("Dadar", "दादर", "दादर"),
    "DDR": ("Dadar", "दादर", "दादर"),
    "ADH": ("Andheri", "अंधेरी", "अंधेरी"),
    "KHAR": ("Khar Road", "खार रोड", "खार रोड"),
    "KHAG": ("Kharghar", "खारघर", "खारघर"),
    "CSMT": ("Chhatrapati Shivaji Maharaj Terminus", "मुंबई सीएसएमटी", "मुंबई सीएसएमटी"),
}
METRO = {
    "versova": ("Versova", "वर्सोवा", "वर्सोवा"),
    "andheri": ("Andheri", "अंधेरी", "अंधेरी"),
    "andheri_west": ("Andheri West", "अंधेरी पश्चिम", "अंधेरी पश्चिम"),
    "csmt": ("CSMT", "सीएसएमटी", "सीएसएमटी"),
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
        ("CSMT", ("rail:CSMT", "metro:csmt")),
        ("Antheri", ("rail:ADH", "metro:andheri")),  # not Andheri West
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
        "via": None,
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
    return plain(asyncio.run(orchestrator.answer(asked, stations, now=NOW)))


def test_next_train(monkeypatch, stations):
    found = [journey(23, 70), journey(20, 75), journey(27, 74, rides=2), journey(31, 78)]
    assert reply(monkeypatch, stations, query(), found) == (
        "🚆 Kanjur Marg → Kalyan\nLeave 2:23 PM, reach 3:10 PM\n47 min · direct\n\n"
        "🚆 Take the 2:23 Kalyan local\nCentral line\n\n"
        "Next trains\n2:31 Kalyan local, reach 3:18\n\n"
        "🕒 From the timetable, not live."
    )


def test_marathi_reply_uses_marathi_names(monkeypatch, stations):
    text = reply(monkeypatch, stations, query(language="mr"), [journey(23, 70)])
    assert text.startswith(
        "🚆 कांजूर मार्ग → कल्याण जंक्शन\n"
        "दुपारी 2:23 वाजता निघा,\n3:10 वाजता पोहोचाल\n47 मिनिटे · थेट गाडी\n\n"
        "🚆 2:23 ची कल्याण जंक्शन लोकल पकडा\nमध्य मार्ग"
    )


def test_long_walks_are_shown(monkeypatch, stations):
    text = reply(monkeypatch, stations, query(), [journey(23, 70, walk_after=14)])
    assert "Get off at Kalyan at 3:10\n\n2. 🚶 Walk 14 min to Kalyan station" in text


def test_arrival_time_includes_the_walk(monkeypatch, stations):
    late = replace(journey(23, 70, walk_after=14), ends=NOW + timedelta(minutes=84))
    assert "reach 3:24 PM" in reply(monkeypatch, stations, query(), [late])


def test_board_leaves_out_trains_that_end_here(monkeypatch, stations):
    found = [
        Departure((None, "Western line"), towards, NOW + timedelta(minutes=5))
        for towards in ("Dadar", "Kalwa")
    ]
    text = reply(monkeypatch, stations, query("Dadar", None), found)
    assert "2:05 Kalwa local" in text
    assert "Dadar local" not in text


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
    assert reply(monkeypatch, stations, asked) == plain(say(key, "en"))


def test_planner_down(monkeypatch, stations):
    text = reply(monkeypatch, stations, query(), error=PlannerDown("x"))
    assert text == plain(say("down", "en"))


def test_a_time_that_has_passed_means_tomorrow():
    asked = query(time={"type": "depart_at", "value": "09:00"}).time
    assert orchestrator.start_time(asked, NOW) == datetime(2026, 12, 25, 9, 0, tzinfo=IST)


def test_every_language_has_every_reply():
    assert TEXT["en"].keys() == TEXT["hi"].keys() == TEXT["mr"].keys()


def with_live(monkeypatch, stations, found, statuses: dict, asked=None) -> str:
    """`statuses` maps minutes from NOW to (type, delay, platform)."""

    async def fake(trains, now):
        return {
            t: Status(kind, "", delay, platform)
            for t in trains
            for leaving, (kind, delay, platform) in statuses.items()
            if t.departs == NOW + timedelta(minutes=leaving)
        }

    monkeypatch.setattr(orchestrator.railradar, "statuses", fake)
    return reply(monkeypatch, stations, asked or query(), found)


def test_live_delay_and_platform(monkeypatch, stations):
    text = with_live(monkeypatch, stations, [journey(23, 70)], {23: ("upcoming", 7, "3")})
    assert (
        "Take the 2:23 Kalyan local\nPlatform 3 · Central line\n🔴 7 min late, leaves 2:30" in text
    )
    assert "RailRadar's estimates" in text


def test_late_train_that_should_have_left_is_still_offered(monkeypatch, stations):
    found = [journey(-10, 37), journey(23, 70)]
    text = with_live(monkeypatch, stations, found, {-10: ("upcoming", 14, None)})
    assert "Leave 2:04 PM, reach 2:51 PM" in text
    assert "Take the 1:50 Kalyan local" in text
    assert "leaves 2:04" in text


def test_a_board_is_in_the_order_of_the_times_it_shows(monkeypatch, stations):
    """2:19, 2:30, 2:23 looked mixed up, though the late ones really leave in that order."""
    found = [Departure((None, "Central line"), "Kalyan", NOW + timedelta(minutes=n), str(n),
                       "rail:KJMG") for n in (19, 23, 30)]  # fmt: skip
    live = {19: ("upcoming", 7, "1"), 23: ("upcoming", 8, "1"), 30: ("upcoming", 0, "2")}
    text = with_live(monkeypatch, stations, found, live, query(destination=None))
    times = [text.index(time) for time in ("2:19 Kalyan", "2:23 Kalyan", "2:30 Kalyan")]
    assert times == sorted(times)
    assert "7 min late (2:26)" in text


def test_trains_that_have_gone_are_not_offered(monkeypatch, stations):
    found = [journey(-10, 37), journey(2, 49), journey(23, 70)]
    text = with_live(monkeypatch, stations, found, {2: ("departed", 0, "1")})
    assert "1:50" not in text
    assert "2:02" not in text
    assert "Leave 2:23 PM" in text


def test_cancelled_trains_are_named_but_not_offered(monkeypatch, stations):
    found = [journey(20, 67), journey(23, 70)]
    text = with_live(monkeypatch, stations, found, {20: ("cancelled", 0, None)})
    assert "Leave 2:23 PM" in text and "2:20 →" not in text
    assert "Cancelled: 2:20 Kalyan" in text


def test_trains_without_live_data_are_not_called_live(monkeypatch, stations):
    statuses = {23: ("scheduled", 0, "5"), 31: ("not-started", 0, None)}
    text = with_live(monkeypatch, stations, [journey(23, 70), journey(31, 78)], statuses)
    assert "🟢" not in text
    assert "Platform 5" in text
    assert text.endswith(plain(say("timetable", "en")))


def test_warns_when_a_late_train_may_miss_the_change(monkeypatch, stations):
    first = journey(10, 30).rides[0]
    second = replace(
        first, departs=NOW + timedelta(minutes=35), arrives=NOW + timedelta(minutes=60)
    )
    trip = replace(journey(10, 60), rides=(first, second))
    asked = query(intent="plan_trip")
    assert "may miss" in with_live(
        monkeypatch, stations, [trip], {10: ("upcoming", 9, None)}, asked
    )
    assert "may miss" not in with_live(
        monkeypatch, stations, [trip], {10: ("upcoming", 3, None)}, asked
    )


def test_a_much_faster_trip_with_a_change_is_added(monkeypatch, stations):
    found = [journey(35, 111), journey(14, 90, rides=2), journey(10, 85, rides=2)]
    text = reply(monkeypatch, stations, query(), found)
    assert text.startswith("🚆 Kanjur Marg → Kalyan\nLeave 2:35 PM, reach 3:51 PM\n")
    assert "🚆 Faster with a change: 1 h 15 min\nLeave 2:10 PM, reach 3:25 PM" in text
    assert "2:14" not in text


def test_a_slightly_faster_trip_is_not_added(monkeypatch, stations):
    text = reply(monkeypatch, stations, query(), [journey(35, 111), journey(14, 102, rides=2)])
    assert "Faster" not in text


def test_a_faster_trip_with_a_change_it_would_miss_is_not_added(monkeypatch, stations):
    first = journey(10, 30).rides[0]
    second = replace(
        first, departs=NOW + timedelta(minutes=35), arrives=NOW + timedelta(minutes=60)
    )
    trip = replace(journey(10, 60), rides=(first, second))
    found = [journey(35, 111), trip]
    assert "Faster" in with_live(monkeypatch, stations, found, {10: ("upcoming", 2, None)})
    for late in (4, 5, 9):  # 5 would arrive just as the next train leaves
        status = {10: ("upcoming", late, None)}
        assert "Faster" not in with_live(monkeypatch, stations, found, status)
    assert "Faster" not in with_live(monkeypatch, stations, found, {10: ("cancelled", 0, None)})


def test_a_faster_trip_today_beside_a_direct_train_tomorrow(monkeypatch, stations):
    found = [journey(900, 960), journey(30, 90, rides=2)]
    text = reply(monkeypatch, stations, query(), found)
    assert text.startswith("🚆 Kanjur Marg → Kalyan\nLeave 5:00 AM tomorrow, reach 6:00 AM")
    assert "Faster with a change: 60 min\nLeave 2:30 PM today, reach 3:30 PM" in text


def test_emojis_only_mark_known_replies():
    assert EMOJI.keys() <= TEXT["en"].keys()


def test_a_walk_that_should_have_started_already_is_not_offered(monkeypatch, stations):
    late = replace(journey(5, 50), starts=NOW - timedelta(minutes=17), walk_before=22)
    in_time = replace(journey(30, 75), starts=NOW + timedelta(minutes=8), walk_before=22)
    text = reply(monkeypatch, stations, query(), [late, in_time])
    assert "1:43" not in text
    assert "Leave 2:08 PM, reach 3:15 PM" in text
    assert "1. 🚶 Walk 22 min\nto Kanjur Marg station\n\n2. 🚆 Take the 2:30" in text


def test_every_name_of_csmt_finds_its_trains_and_its_metro():
    assert NICKNAMES["rail:CSMT"] == NICKNAMES["metro:csmt"]
    assert {"csmt", "cst", "vt", "वीटी", "छत्रपती शिवाजी महाराज टर्मिनस"} <= set(CSMT)


@pytest.mark.parametrize(
    "walk, boards, elsewhere",
    [(9, "metro:csmt", True), (0, "metro:csmt", False), (9, "rail:MSD", False)],
)
def test_walking_from_one_csmt_to_the_other_is_no_trip_of_its_own(walk, boards, elsewhere):
    now = datetime(2026, 12, 25, 12, 0, tzinfo=IST)
    ride = otp.Ride("SUBWAY", ("3", None), "Aarey", "CSMT", "BKC", now, now, stop=boards)
    trip = otp.Journey(now, now, (ride,), "rail:CSMT", "metro:bkc", walk, 0)
    origin = Place(("rail:CSMT", "metro:csmt"))
    assert orchestrator._starts_elsewhere(trip, origin) == elsewhere


def test_grammar_that_was_wrong_before():
    """A commuter pointed these out. "समय" is plural here, and a delay needs its "की"."""
    hindi = TEXT["hi"]
    assert say("late", "hi", n=19, t="12:51").endswith("19 मिनट की देरी, 12:51 बजे छूटेगी")
    assert "पहुँचेंगे" in hindi["leave"]
    assert not [key for key, text in hindi.items() if "समय टाइमटेबल के अनुसार है।" in text]
    assert not [key for key, text in hindi.items() if "देख पा रहा।" in text]
