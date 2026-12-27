"""Famous places: the list that people check, and what we suggest from it."""

import asyncio
import csv
from datetime import datetime, time, timedelta

import pytest
from test_buses import NOW, data, said  # noqa: F401, `data` is a fixture

from app import orchestrator
from app.channels.telegram import with_buttons
from app.replies.markup import plain
from app.replies.render import SIGHTS, TEXT, say
from app.sessions.store import Session
from app.stops import sights as module
from app.stops.landmarks import Spot, km, pin
from app.stops.resolver import Stations
from app.stops.sights import DAYS, FAMOUS, KINDS, Sights
from app.transit.buses import Bus, Buses
from app.transit.day import Stop, Way, best_order
from app.transit.otp import IST

COLUMNS = next(csv.reader(FAMOUS.open(encoding="utf-8-sig")))
STATUSES = {"official", "tourism", "open", "check", "missing", "closed"}
# NOW is Thursday 24 December, 2 pm
MONDAY = datetime(2026, 12, 28, 10, 0, tzinfo=IST)


def row(name, lat, kind="landmark", status="official", **more) -> dict:
    known = {"name": name, "kind": kind, "lat": lat, "lon": 72.88, "status": status}
    return {**dict.fromkeys(COLUMNS, ""), "fame": 1, "visit_minutes": 60, **known, **more}


ROWS = [  # north of Kurla, which is at 19.0003
    row("Big Museum", 19.01, "museum", fame=3, hours="10:00-18:00", closed="Monday",
        fee_adult_inr=100, visit_minutes=120, name_hi="बड़ा म्यूज़ियम", name_mr="मोठे संग्रहालय"),
    row("Old Temple", 19.02, "temple", "check", fame=2, hours="06:00-13:00 16:00-21:00",
        other_hours="Sunday 08:00-12:00", fee_adult_inr=0, also="Old Mandir;जुने मंदिर"),
    row("Sea Walk", 19.03, "seafront", "open", kids="yes"),
    row("Small Fort", 19.035, "fort", "missing"),
    row("Burnt House", 19.01, status="closed", fame=3),
    row("Far Island", 18.5, "caves", fame=3, hours="09:00-17:00"),
]  # fmt: skip


@pytest.fixture
def listed(tmp_path):
    path = tmp_path / "famous.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, COLUMNS)
        writer.writeheader()
        writer.writerows(ROWS)
    return Sights(path)


@pytest.fixture
def ask(data, listed, monkeypatch, tmp_path):  # noqa: F811
    """One chat. Every ride takes 30 minutes."""
    monkeypatch.setattr(orchestrator, "buses", Buses(data / "buses.sqlite"))
    stations = Stations(data, tmp_path / "none.csv")
    stations.sights = listed
    whole, session = orchestrator._answer, Session(chat=1)

    async def answer(trip, stations, asked, now):
        if trip.intent != "plan_trip":
            return await whole(trip, stations, asked, now)
        when = orchestrator.start_time(trip.time, now)
        ends = when + timedelta(minutes=30)
        asked.way = Way(when, ends, before=Bus("9", "", "", trip.destination, when, ends, False))
        return ""

    monkeypatch.setattr(orchestrator, "_answer", answer)

    def one(query, now=NOW) -> str:
        return plain(asyncio.run(orchestrator.answer(query, stations, session, now)))

    one.session, one.stations = session, stations
    return one


def look(origin=None, **changes):
    return said(origin, None, "any", **{"intent": "sights", **changes})


def outing(*stops, origin="Kurla", **changes):
    visits = [{"place": stop} for stop in stops]
    return said(origin, None, "any", **{"intent": "itinerary", "stops": visits, **changes})


# The real list


def test_every_row_of_the_list_can_be_used():
    with FAMOUS.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    assert len({row["name"] for row in rows}) == len(rows) >= 40
    for one in rows:
        what = one["name"]
        assert one["status"] in STATUSES, what
        assert one["kind"] in SIGHTS, what
        assert one["closed"] in ("", *DAYS), what
        assert one["kids"] in ("", "yes"), what
        assert 1 <= int(one["fame"]) <= 3 and 10 <= int(one["visit_minutes"]) <= 480, what
        assert 18.8 < float(one["lat"]) < 19.4 and 72.7 < float(one["lon"]) < 73.2, what
        assert all("\u0900" <= one[k].strip()[0] <= "\u097f" for k in ("name_hi", "name_mr")), what
        if one["status"] in ("official", "tourism"):
            assert one["source"].startswith("https://"), what
        if one["status"] in ("check", "missing", "closed") and not one["checked_by"]:
            assert one["to_check"], what
    for sight in Sights().all:
        for opens, closes in sight.hours or ():
            assert opens < closes, sight.spot.names["en"]


def test_a_name_is_only_one_place():
    known: dict[str, str] = {}
    real = Sights()
    for sight, others in zip(real.all, real.others, strict=True):
        for name in [*sight.spot.names.values(), *others]:
            key = module.normalise(name)
            assert known.setdefault(key, sight.spot.names["en"]) == sight.spot.names["en"], name


def test_every_kind_can_be_asked_for():
    assert set().union(*KINDS.values()) == set(SIGHTS)


# When it is open


def at(hour, minute=0, day=NOW):
    return day.replace(hour=hour, minute=minute)


HOUR = timedelta(hours=1)


@pytest.mark.parametrize(
    "name, arrives, begins, problem, limit",
    [
        ("Big Museum", at(11), at(11), "", None),
        ("Big Museum", at(9), at(10), "opens", time(10)),
        ("Big Museum", at(17, 5), at(17, 5), "", None),  # ten minutes short is fine
        ("Big Museum", at(17, 15), at(17, 15), "closes", time(18)),
        ("Big Museum", at(17, 30), at(17, 30), "closes", time(18)),
        ("Big Museum", at(20), at(20), "closes", time(18)),
        ("Big Museum", at(11, day=MONDAY), at(11, day=MONDAY), "closed", None),
        ("Old Temple", at(14), at(16), "opens", time(16)),  # after its lunch break
        ("Old Temple", datetime(2026, 12, 27, 14, tzinfo=IST), None, "closes", time(12)),
        ("Sea Walk", at(23), at(23), "", None),
        ("Small Fort", at(11), at(11), "", None),  # we don't know
        ("Burnt House", at(11), at(11), "closed", None),
    ],
)
def test_visits(listed, name, arrives, begins, problem, limit):
    assert listed.find(name).visit(arrives, HOUR) == (begins or arrives, problem, limit)


def test_who_checked_it_makes_it_sure(tmp_path):
    path = tmp_path / "one.csv"
    with path.open("w", encoding="utf-8", newline="") as file:  # Excel may leave out the mark
        writer = csv.DictWriter(file, COLUMNS)
        writer.writeheader()
        writer.writerows([ROWS[3], {**ROWS[3], "name": "Other Fort", "checked_by": "AK"}])
    assert [sight.sure for sight in Sights(path).all] == [False, True]


# What we suggest


def test_near_a_place(ask):
    text = ask(look("Kurla"))
    assert text.startswith("🏛️ Places to see near Kurla\n\n🖼️ Big Museum\n🕒 10:00 AM to 6:00 PM")
    assert "⏳ About 2 h · ₹100 · 1.5 km away" in text
    assert "Sea Walk\n🕒 Open all day" in text
    assert "Burnt House" not in text and "Far Island" not in text
    # At 2 pm the temple is closed for lunch, but it opens again
    assert "🕒 6:00 AM to 1:00 PM\n🕒 4:00 PM to 9:00 PM" in text and "Free entry" in text
    assert "tickets first: Old Temple, Small Fort." in text
    assert text.endswith(plain(say("sights_start", "en")))


def test_closed_days_and_late_evenings(ask):
    assert "Big Museum" not in ask(look(), MONDAY)
    assert "Big Museum" in ask(look(time={"type": "now", "value": None, "day": "tomorrow"}), MONDAY)
    late = ask(look(), at(21))
    assert "in Mumbai (tomorrow)" in late and "Big Museum" in late
    early = ask(look(), at(5))
    assert "tomorrow" not in early and "Big Museum" in early
    tonight = ask(look(time={"type": "now", "value": None, "day": "today"}), at(21))
    assert "Sea Walk" in tonight and "Big Museum" not in tonight


def test_by_interest(ask):
    assert "Temples in Mumbai" in (text := ask(look(interest="temple")))
    assert "Old Temple" in text and "Big Museum" not in text
    assert "Sea Walk" in ask(look(interest="kids"))
    island = ask(look(interest="history"))
    assert "Far Island" in island and plain(say("sight_far", "en")) in island
    # Nothing to plan with only the island
    assert "Far Island" not in [visit.place for visit in ask.session.plan.stops]
    assert ask(look(interest="market")) == plain(say("no_sights", "en"))


def test_only_as_many_as_they_have_time_for(ask):
    text = ask(look("Kurla", minutes_free=180))
    assert "Big Museum" in text and "Sea Walk" not in text
    assert text.count("⏳") == 1
    assert ask(look("Kurla", minutes_free=240)).count("⏳") == 2


@pytest.mark.parametrize(
    "minutes, hours", [(None, None), (180, 3), (240, 4), (480, 8), (720, 4), (1440, 8)]
)
def test_half_a_day_is_not_twelve_hours(minutes, hours):
    expected = hours and timedelta(hours=hours)
    assert orchestrator._free_time(look(minutes_free=minutes)) == expected


def test_a_question_after_it(ask):
    ask(look("Kurla", time={"type": "now", "value": None, "day": "sunday"}))
    text = ask(look(interest="temple", follow_up=True))
    assert "Temples near Kurla (Sunday)" in text and "8:00 AM to 12:00 PM" in text


def test_then_we_plan_it(ask):
    ask(look("Versova"))
    ask(look("Kurla"))
    assert ask.session.missing == "origin"
    text = ask(said("Kurla", None, "any", intent="plan_trip", follow_up=True))
    assert "Your plan: 4 places" in text and "Big Museum" in text
    text = ask(outing(origin=None, stops=[{"place": "Sea Walk", "minutes": 0}], follow_up=True))
    assert "Your plan: 3 places" in text and "Sea Walk" not in text


def test_near_them_and_one_tap(ask):
    assert ask(look("near me")) == plain(say("share", "en"))
    here = pin(19.0003, 72.8803)
    text = plain(asyncio.run(orchestrator.share(here, "en", ask.stations, ask.session, NOW)))
    assert "Places to see near you" in text and "start from" not in text
    _, buttons = with_buttons("", ask.session)
    assert buttons == [("🗺️ Plan this trip", f"{ask.session.reply_id}:day")]
    assert "From Your location" in ask(ask.session.press("day"))


def test_a_place_we_do_not_know(ask):
    assert "Xyzzyville" in ask(look("Xyzzyville"))
    assert ask.session.missing == "origin"
    assert "near Kurla" in ask(said("Kurla", None, "any", intent="plan_trip", follow_up=True))


def test_a_day_we_pick(ask):
    text = ask(outing())
    assert "Big Museum" in text and "I picked these places" in text and "“skip " in text
    assert "Shall I plan" not in text
    assert "Shall I plan" in ask(outing(origin="Mumbai"))  # but where do they start?


# In a plan


def test_a_plan_says_what_is_closed(ask):
    text = ask(outing("Big Museum", "Sea Walk"), MONDAY)
    assert "stay 2 h\n⛔ Closed on Monday" in text
    assert "first:" not in text  # we are sure about both
    assert "Reported closed for now" in ask(outing("Burnt House"))
    assert "⚠️ Closes at 6:00 PM" in ask(outing("Big Museum"), at(16, 30))


def test_they_leave_later_if_it_opens_later(ask):
    text = ask(outing("Big Museum"), at(8))
    assert "Start 9:40 AM" in text
    assert "Reach at about 10:00 AM · stay 2 h\n🕒 Opens at 10:00 AM" in text
    assert "finish at about 12:00 PM" in text


def test_the_order_fits_the_hours(ask):
    """The museum is nearer, but it closes soon after the temple opens again."""
    names = ("Sea Walk", "Big Museum")
    text = ask(outing(*names), at(15))
    assert text.index("1. Big Museum") < text.index("2. Sea Walk")
    text = ask(outing("Old Temple", "Big Museum"), at(11, 30))
    assert "1. Old Temple" in text and plain(say("plan_order", "en")) not in text


def test_one_place_by_two_names(ask):
    assert "Your plan: 1 place" in ask(outing("Old Temple", "जुने मंदिर", "Old Mandir"))


@pytest.mark.parametrize("language", TEXT)
def test_every_language(ask, language):
    for interest in (None, "museum", "kids", "history"):
        text = ask(look("Kurla", interest=interest, language=language))
        assert "{" not in text and say(f"sights_{interest or 'any'}", language) in text
    day = say("day_0", language)
    assert day in ask(outing("Big Museum", language=language), MONDAY)
    assert plain(say("sight_opens", language, t="")).strip()[:5] in ask(
        outing("Big Museum", language=language), at(8)
    )


# Finding them


def test_a_temple_is_not_the_station_with_its_name(data, tmp_path):  # noqa: F811
    places = tmp_path / "places.csv"
    places.write_text("en,hi,mr,others,lat,lon,rank\n", encoding="utf-8")
    stations = Stations(data, places)
    assert stations.find("Kurla")
    path = tmp_path / "far.csv"
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, COLUMNS)
        writer.writeheader()
        writer.writerow(row("Kurla", 19.05))
    stations.sights = Sights(path)
    assert stations.find("Kurla") is None
    assert stations.spot("Kurla").lat == 19.05


def test_a_place_with_almost_the_same_name(data, tmp_path):  # noqa: F811
    places = tmp_path / "places.csv"
    places.write_text(
        "en,hi,mr,others,lat,lon,rank\nAmba Devi Temple,,,,19.2,72.9,1\n", encoding="utf-8"
    )
    stations = Stations(data, places)
    assert stations.sight("Amba Devi Temple") is None
    assert stations.spot("Amba Devi Temple").lat == 19.2
    assert stations.sight("Mumba Devi Temple").spot.names["en"] == "Mumbadevi Temple"


def test_spelling(listed):
    assert listed.find("big musuem").spot.names["en"] == "Big Museum"
    assert listed.find("Big Mall") is None and listed.find("Temple") is None
    real = Sights()
    for name in (
        "Mahalakshmi Mandir",
        "Byculla Zoo",
        "राणीची बाग",
        "CSMVS",
        "prince of wales museum",
    ):
        assert real.find(name), name
    assert real.find("Mahalaxmi") is None and real.find("Juhu") is None  # these are areas


def test_close_together_when_time_is_short():
    chosen = Sights().suggest(
        at(9), at(21), None, None, 4, lambda spot: spot.lon < 72.9, timedelta(hours=6)
    )
    a = chosen[0].spot
    assert len(chosen) > 1
    assert all(km((a.lat, a.lon), (s.spot.lat, s.spot.lon)) <= 15 for s in chosen)


def test_order_without_a_time_is_only_about_distance(listed):
    home = Stop("home", Spot({"en": "home"}, 19.0, 72.88, 1))
    stops = [Stop(s.spot.names["en"], s.spot, sight=s) for s in reversed(listed.all[:3])]
    names = ["Big Museum", "Old Temple", "Sea Walk"]
    assert [stop.name for stop in best_order(home, stops, None)] == names
