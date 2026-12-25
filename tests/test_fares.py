"""Ticket prices, and the buttons that open the app or chat that sells the tickets."""

import asyncio
import json
import zipfile
from datetime import datetime, timedelta

import httpx
import pytest

from app.channels import telegram as channel
from app.channels.telegram import Telegram, with_buttons
from app.replies import render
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


def test_which_tickets_a_trip_needs():
    rides = [TRAIN, metro("a:l1", "b:l1", "1"), metro("b:7", "c", "7"), metro("c", "d", "2A")]
    assert fares.to_buy(rides) == ["train", "1", "7/2A"]
    # Also if we don't know the price
    assert fares.to_buy([ride("rail:DR", "rail:VSH"), metro("a:l1", "d", "1")]) == ["train", "1"]


CHAT_1, CHAT_2A = "https://wa.me/919670008889?text=Hi", "https://wa.me/918652635500?text=Hi"


@pytest.mark.parametrize(
    "needed, expected",
    [
        (["train"], [("🎟️ Buy ticket", render.RAILONE)]),
        (["2A/7"], [("🎟️ Buy ticket", CHAT_2A)]),
        (["train", "1"], [("🎟️ Train ticket", render.RAILONE), ("🎟️ Metro 1 ticket", CHAT_1)]),
        # One chat sells tickets for both lines
        (["2A", "7"], [("🎟️ Metro 2A ticket", CHAT_2A)]),
        # The bus is paid on board, and this metro has no chat that we know of
        (["train", "bus"], [("🎟️ Train ticket", render.RAILONE)]),
        (["train", "NM1"], [("🎟️ Train ticket", render.RAILONE)]),
        (["NM1"], []),
        (["bus"], []),
        ([], []),
    ],
)
def test_the_button_opens_the_app_or_chat_itself(needed, expected):
    _, buttons = with_buttons("a trip", Session(tickets=needed, buttons=["later"]))
    assert [label for label, _ in buttons] == [label for label, _ in expected] + ["⏩ Later times"]
    assert buttons[:-1] == expected


def sent(run) -> list:
    calls = []

    def respond(request):
        calls.append((request.url.path.split("/")[-1], json.loads(request.content)))
        return httpx.Response(200, json={"ok": True, "result": True})

    client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    asyncio.run(run(Telegram("1:x", client)))
    return calls


@pytest.mark.parametrize("language", TEXT)
def test_telegram_gets_it_as_a_link(language):
    buttons = render.ticket_buttons(["train", "1"], language)
    [(_, message)] = sent(lambda telegram: telegram.send_text(42, "a trip", buttons))
    [row] = message["reply_markup"]["inline_keyboard"]
    assert [set(key) for key in row] == [{"text", "url"}] * 2


def test_a_button_from_before_sends_no_message():
    """They used to answer with a message about tickets."""
    chat = {"id": 42, "type": "private"}
    pressed = {"id": "1", "data": "ticket:en:train.s10", "message": {"message_id": 5, "chat": chat}}
    calls = sent(lambda telegram: channel.handle_press(pressed, telegram, None, Sessions()))
    assert "sendMessage" not in [method for method, _ in calls]
    assert "older question" in calls[0][1]["text"]
