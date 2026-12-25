"""Ticket prices, and the button that says where to buy tickets."""

import asyncio
import json
import zipfile
from datetime import datetime, timedelta

import httpx
import pytest

from app.channels import telegram as channel
from app.channels.telegram import TICKET, Telegram, with_buttons
from app.replies import render
from app.replies.markup import plain, to_html
from app.replies.render import TEXT
from app.sessions.store import Session, Sessions
from app.transit import fares as fares_module
from app.transit.fares import Fares, Ticket, fares
from app.transit.otp import IST, Journey, Ride, _stay_on

NOW = datetime(2026, 12, 25, 18, 0, tzinfo=IST)

RAIL = {
    "fare_products": """fare_product_id,fare_media_id,amount
sj_second_10,paper,10.00
sj_second_10,app,10.00
sj_first_60,paper,60.00
sj_ac_emu_70,paper,70.00
""",
    "stop_areas": "area_id,stop_id\narea_DR,DR\narea_TNA,TNA\narea_VSH,VSH\n",
    "fare_leg_rules": """network_id,from_area_id,to_area_id,fare_product_id
x,area_DR,area_TNA,sj_second_10
x,area_DR,area_TNA,sj_first_60
ac,area_DR,area_TNA,sj_ac_emu_70
""",
}
METRO = {
    "stops": "stop_id,zone_id\na:l1,a@one\nb:l1,b@one\nb:7,b@two\nc,c\nd,d\n",
    "fare_attributes": """fare_id,price,agency_id
one_20,20.00,one
two_30,30.00,two
two_10,10.00,two
""",
    "fare_rules": """fare_id,origin_id,destination_id
one_20,a@one,b@one
two_30,b@two,d
two_10,b@two,c
two_10,c,d
""",
}


@pytest.fixture(autouse=True)
def prices(monkeypatch, tmp_path):
    for feed, tables in (("rail", RAIL), ("metro", METRO)):
        folder = tmp_path / "raw" / "2026-12-25" / feed
        folder.mkdir(parents=True)
        with zipfile.ZipFile(folder / f"{feed}.gtfs.zip", "w") as z:
            for name, text in tables.items():
                z.writestr(f"{name}.txt", text)
    monkeypatch.setattr(fares, "_raw", tmp_path / "raw")
    lines = {"l1": ("1", "one"), "red": ("7", "two"), "2a": ("2A", "two"), "nm": ("NM1", "three")}

    class FakeMetro:
        routes = lines

    monkeypatch.setattr(fares_module, "metro", FakeMetro())


def ride(a: str, b: str, line: tuple = (None, "Central line")) -> Ride:
    mode = "RAIL" if a.startswith("rail:") else "SUBWAY"
    later = NOW + timedelta(minutes=20)
    return Ride(mode, line, "x", a, b, NOW, later, stop=a, get_off=b)


def metro(a: str, b: str, line: str) -> Ride:
    return ride(f"metro:{a}", f"metro:{b}", (line, None))


TRAIN = ride("rail:DR", "rail:TNA")


def test_a_train():
    assert fares.tickets([TRAIN]) == [Ticket("train", 10, 60)]


def test_one_ticket_for_two_trains():
    change = [ride("rail:DR", "rail:VSH"), ride("rail:VSH", "rail:TNA", (None, "Harbour line"))]
    assert fares.tickets(change) == [Ticket("train", 10, 60)]


def test_an_ac_local_costs_more_even_for_a_part_of_the_way():
    ac = ride("rail:VSH", "rail:TNA", (None, "Central line AC local"))
    expected = [Ticket("train", 70, ac=True, ordinary=10)]
    assert fares.tickets([ride("rail:DR", "rail:VSH"), ac]) == expected


def test_one_ticket_within_a_metro_operator_and_two_between_them():
    same = [metro("b:7", "c", "7"), metro("c", "d", "2A")]
    assert fares.tickets(same) == [Ticket("metro", 30)]
    assert fares.tickets([metro("a:l1", "b:l1", "1"), *same]) == [
        Ticket("metro", 20),
        Ticket("metro", 30),
    ]


@pytest.mark.parametrize(
    "rides",
    [
        [TRAIN, metro("a:l1", "d", "1")],  # one part is unknown, so the total would be wrong
        [ride("rail:DR", "rail:VSH")],
        [ride("rail:DR", "")],
        [metro("a:l1", "b:l1", "NM1")],
        [metro("a:l1", "b:l1", "new")],
    ],
)
def test_no_price_is_better_than_a_wrong_one(rides):
    assert fares.tickets(rides) == []
    assert render.fare(rides, "en") == ""


def test_without_fares_in_the_timetable(tmp_path):
    assert Fares(tmp_path).tickets([TRAIN, metro("a:l1", "b:l1", "1")]) == []


def test_new_fares_are_read_after_an_update(tmp_path):
    assert fares.tickets([TRAIN])
    fares._raw = tmp_path / "empty"
    assert fares.tickets([TRAIN])  # still the old ones
    fares.reload()
    assert not fares.tickets([TRAIN])


@pytest.mark.parametrize(
    "rides, by_bus, expected",
    [
        ([TRAIN], False, "₹10 · first class ₹60"),
        ([TRAIN], True, "₹10 + bus fare"),
        ([metro("a:l1", "b:l1", "1")], False, "₹20"),
        ([TRAIN, metro("a:l1", "b:l1", "1")], False, "₹30 (🚆 ₹10 + 🚇 ₹20)"),
        (
            [ride("rail:DR", "rail:TNA", (None, "Central line AC local"))],
            False,
            "AC ₹70 · ordinary train ₹10",
        ),
    ],
)
def test_the_line_in_a_reply(rides, by_bus, expected):
    assert render.fare(rides, "en", by_bus) == f"🎟️ {expected}"


def test_rides_joined_into_one_end_where_the_second_does():
    first, second = metro("a:l1", "b:l1", "1"), metro("b:l1", "c", "1")
    joined = _stay_on(Journey(NOW, NOW, (first, second), "a", "c", 0, 0, (0,)))
    assert [r.get_off for r in joined.rides] == ["metro:c"]


def test_what_the_button_carries():
    rides = [TRAIN, metro("a:l1", "b:l1", "1"), metro("b:7", "c", "7"), metro("c", "d", "2A")]
    assert fares.to_buy(rides) == ["train.s10.f60", "1.m20", "7/2A.m30"]
    ac = ride("rail:DR", "rail:TNA", (None, "Central line AC local"))
    assert fares.to_buy([ac]) == ["train.a70.s10"]
    assert fares.to_buy([ride("rail:DR", "rail:VSH"), metro("a:l1", "d", "1")]) == ["train", "1"]


def test_both_ways_is_only_in_the_ticket_message():
    text = plain(render.tickets(["train.s10.f60", "1.m20", "bus"], "en"))
    assert "Second class: ₹10 · both ways ₹20\nFirst class: ₹60 · both ways ₹120" in text
    assert "₹20 · both ways ₹40" in text
    assert "both ways" not in render.fare([TRAIN], "en")


def test_the_same_seller_is_named_once():
    text = plain(render.tickets(["2A.m20", "7/2A.m30", "train.s5", "train.s5"], "en"))
    assert text.count("Metro line 2A") == 1 and text.count("RailOne") == 1
    assert text.count("₹5 ·") == 1


@pytest.mark.parametrize("language", TEXT)
def test_where_to_buy(language):
    text = render.tickets(["train.s10.f60", "2A/7.m30", "3", "NM1.m10", "bus"], language)
    html = to_html(text)
    assert html.count("https://wa.me/") == 2  # lines 2A and 7 share a number
    assert "https://wa.me/918652635500?text=Hi" in html
    assert f'<a href="{render.RAILONE}">' in html
    assert "BEST" in text and "\x01" not in plain(text)


def press(data: str) -> tuple[list, dict]:
    calls = []

    def respond(request):
        calls.append((request.url.path.split("/")[-1], json.loads(request.content)))
        return httpx.Response(200, json={"ok": True, "result": True})

    telegram = Telegram("1:x", httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    chat = {"id": 42, "type": "private"}
    pressed = {"id": "1", "data": data, "message": {"message_id": 5, "chat": chat}}
    asyncio.run(channel.handle_press(pressed, telegram, None, Sessions()))
    return calls


def test_the_button_works_on_old_messages_and_the_others_stay():
    known = ["train.s20.f105.a120", "2A/7.m60", "1.m40", "3.m70", "M.m40", "NM1.m30", "bus"]
    session = Session(tickets=known, buttons=["later"])
    _, buttons = with_buttons("a trip", session)
    assert [label for label, _ in buttons] == ["🎟️ Buy ticket", "⏩ Later times"]
    data = buttons[0][1]
    assert data.startswith(TICKET) and len(data.encode()) <= 64  # the most Telegram allows
    calls = press(data)
    assert [method for method, _ in calls] == ["answerCallbackQuery", "sendMessage"]
    assert "RailOne" in calls[1][1]["text"]


def test_no_button_without_a_trip():
    assert with_buttons("hello", Session())[1] == []


@pytest.mark.parametrize(
    "data", ["ticket:", "ticket:xx:", "ticket:en:<b>", "ticket:en:train.s.x9.s<b>"]
)
def test_strange_data_does_no_harm(data):
    assert [method for method, _ in press(data)] == ["answerCallbackQuery", "sendMessage"]
