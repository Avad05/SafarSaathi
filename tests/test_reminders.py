import asyncio
import json
from datetime import datetime, timedelta

import httpx
import pytest

from app import orchestrator, reminding
from app.channels import telegram as channel
from app.channels.telegram import Telegram
from app.replies import render
from app.replies.markup import plain
from app.replies.render import TEXT, say
from app.sessions.reminders import Leaving, Reminder, Reminders, reminders
from app.sessions.store import Session, Sessions
from app.stops.resolver import Place
from app.transit import otp
from app.transit.buses import Bus
from app.transit.otp import IST, Departure, Journey, Ride
from app.transit.railradar import Status
from app.understanding.schema import Query

NOW = datetime(2026, 12, 25, 14, 0, tzinfo=IST)
CHAT = 42


def at(minutes: float) -> datetime:
    return NOW + timedelta(minutes=minutes)


class Stations:
    def find(self, name, mode="any"):
        return None if name == "Atlantis" else Place((f"rail:{name}",))

    def near(self, name, mode="any"):
        return None

    def name(self, stop, language):
        return stop.removeprefix("rail:")

    def translate(self, name, language):
        return name


def ride(leaves: int, every=None) -> Ride:
    return Ride(
        "RAIL", (None, "Western line"), "Virar", "Dadar", "Virar", at(leaves), at(leaves + 60),
        str(leaves), "metro:Dadar" if every else "rail:Dadar", every,
    )  # fmt: skip


@pytest.fixture
def chat(monkeypatch):
    """One chat. `leaves` are the trains, in minutes from NOW."""
    session = Session(chat=CHAT)

    def send(what, leaves=(8, 25, 45), every=None, now=NOW) -> str:
        async def journeys(*args, **kwargs):
            rides = [ride(n, every) for n in leaves]
            return [Journey(r.departs, r.arrives, (r,), "rail:Dadar", "x", 0, 0) for r in rides]

        async def departures(*args):
            return [Departure((None, "Western line"), "Virar", at(25), "1", "rail:Dadar")]

        monkeypatch.setattr(otp, "journeys", journeys)
        monkeypatch.setattr(otp, "departures", departures)
        monkeypatch.setattr(orchestrator.metro, "every", lambda ride: every)
        asked = session.press(what) if isinstance(what, str) else what
        return plain(asyncio.run(orchestrator.answer(asked, Stations(), session, now)))

    send.session = session
    return send


def said(origin=None, destination=None, intent="set_reminder", time=None, **changes) -> Query:
    fields = {
        "heard": None,
        "language": "en",
        "intent": intent,
        "origin": origin,
        "destination": destination,
        "mode": "any",
        "route": None,
        "via": None,
        "time": {"type": "depart_at" if time else "now", "value": time},
        "follow_up": False,
    }
    return Query(**fields | changes)


def test_a_train_by_its_time(chat):
    text = chat(said("Dadar", "Virar", time="14:25", minutes_before=15))
    assert text == (
        "⏰ Reminder set for 2:10 PM\n\n🚆 2:25 Virar local from Dadar\nWestern line\n\n"
        "I'll message you 15 min before it leaves."
    )
    [saved] = reminders.of(CHAT)
    assert (saved.at, saved.what.number) == (at(10), "25")
    assert chat.session.unset == [(say("btn_cancel", "en"), saved.id)]


def test_the_button_skips_a_train_that_leaves_too_soon(chat):
    chat(said("Dadar", "Virar", "next_arrival"))
    assert chat.session.buttons[-1] == "remind"
    assert "Reminder set for 2:15 PM" in chat("remind")  # 10 minutes before the 14:25


def test_if_all_we_showed_leave_too_soon_it_finds_the_next_one(chat):
    first = said("Dadar", "Virar", "next_arrival")
    chat(first, leaves=(5,))
    assert "Reminder set for 2:15 PM" in chat("remind", leaves=(5, 25))
    assert chat.session.question.time == first.time  # "and after that?" still means the same


def test_no_button_for_a_metro_without_fixed_times(chat):
    chat(said("Dadar", "Virar", "next_arrival"), every=7)
    assert "remind" not in chat.session.buttons


def test_a_follow_up_can_name_one_of_the_trains_shown(chat):
    chat(said("Dadar", "Virar", "next_arrival"))
    text = chat(said(time="14:45", follow_up=True), leaves=())
    assert "Reminder set for 2:35 PM" in text


def test_it_asks_for_the_station_and_then_goes_on(chat):
    first = said(destination="Virar", time="14:45", minutes_before=20)
    assert chat(first) == plain(say("ask_origin", "en"))
    text = chat(said("Dadar", intent="next_arrival", follow_up=True))
    assert "Reminder set for 2:25 PM" in text


def test_a_place_we_do_not_know(chat):
    assert "Atlantis" in chat(said("Atlantis", "Virar", time="14:25"))
    assert reminders.of(CHAT) == []


def test_another_time_than_they_said_is_pointed_out(chat):
    assert chat(said("Dadar", "Virar", time="14:27")).startswith(
        plain(say("nearest_time", "en", asked="2:27 PM", t="2:25 PM"))
    )
    text = chat(said("Dadar", "Virar", time="16:00"), leaves=(180,))
    assert text == plain(say("none_then", "en", asked="4:00 PM", t="5:00 PM"))
    assert len(reminders.of(CHAT)) == 1


def test_too_late_for_a_reminder(chat):
    text = chat(said("Dadar", "Virar", time="14:08"))
    assert text == plain(say("too_soon", "en", t="2:08 PM", n=8))
    assert reminders.of(CHAT) == []


def test_the_metro_needs_no_reminder_unless_they_name_a_time(chat):
    text = chat(said("Dadar", "Virar"), every=7)
    assert text == plain(say("metro_often", "en", n=7))
    assert "every 7 min" in chat(said("Dadar", "Virar", time="14:45"), every=7)


def test_the_same_train_twice_is_one_reminder(chat):
    for minutes in (10, 15):
        chat(said("Dadar", "Virar", time="14:25", minutes_before=minutes))
    assert [r.before for r in reminders.of(CHAT)] == [15]


def test_a_limit_for_each_chat(chat, monkeypatch):
    monkeypatch.setattr(reminding, "MOST", 1)
    chat(said("Dadar", "Virar", time="14:25"))
    assert chat(said("Dadar", "Virar", time="14:45")) == plain(say("too_many", "en", n=1))


def test_seeing_their_reminders(chat):
    assert chat(said(intent="my_reminders")) == plain(say("no_reminders", "en"))
    chat(said("Dadar", "Virar", time="14:25"))
    text = chat(said(intent="my_reminders"))
    assert text == (
        "⏰ Your reminders\n\n"
        "🚆 2:25 Virar local from Dadar\nWestern line\nI'll message you at 2:15 PM."
    )
    [(label, _)] = chat.session.unset
    assert label == "❌ 2:25 PM → Virar"


def test_remind_me_5_minutes_before_is_never_read_as_show_me(chat):
    chat(said("Dadar", "Virar", "next_arrival"))
    text = chat(said(intent="my_reminders", minutes_before=5, follow_up=True))
    assert "Reminder set for 2:03 PM" in text


@pytest.mark.parametrize("language", TEXT)
def test_every_language(chat, monkeypatch, language):
    text = chat(said("Dadar", "Virar", time="14:25", language=language))
    assert "2:15" in text and "2:25" in text
    assert "2:25" in message(monkeypatch, at(15), None)


def message(monkeypatch, now, status) -> str:
    async def statuses(trains, when):
        return dict.fromkeys(trains, status) if status else {}

    monkeypatch.setattr(reminding.railradar, "statuses", statuses)
    return "\n---\n".join(plain(text) for _, text in asyncio.run(reminding.due(now)))


@pytest.mark.parametrize(
    "minutes, status, shown",
    [
        (15, None, "⏰ Leaves in 10 min\n\n🚆 2:25 Virar local from Dadar\nWestern line\n\n🕒"),
        (15, Status("upcoming", "", 0, "4"), "from Dadar\nPlatform 4 · Western line\n🟢 On time"),
        (15, Status("upcoming", "", 12, None), "Leaves in 22 min"),
        (15, Status("upcoming", "", 12, None), "12 min late, leaves 2:37"),
        (15, Status("cancelled", "", 0, None), "❌ This train is cancelled."),
        (15, Status("departed", "", 0, None), "It has probably left"),
        # The bot was off when it should have been sent
        (40, None, "It has probably left"),
    ],
)
def test_the_message(chat, monkeypatch, minutes, status, shown):
    chat(said("Dadar", "Virar", time="14:25"))
    assert message(monkeypatch, at(14), status) == ""
    assert shown in message(monkeypatch, at(minutes), status)


@pytest.mark.parametrize(
    "seen, minutes, shown",
    [
        ((False, None), 14, ""),
        ((False, None), 15, "Leaves in 10 min"),
        ((True, at(19)), 10, "Leaves in 9 min"),  # six minutes early, so say so sooner
        (
            (True, at(35)),
            15,
            "Bus 332 at 2:25 from Kurla Depot\nTowards Juhu\n🟢 Live: leaves 2:35",
        ),
        ((True, None), 12, "It has probably left"),
    ],
)
def test_a_bus_is_watched_because_it_can_be_early(monkeypatch, seen, minutes, shown):
    class Live:
        async def live(self, trip, stop):
            assert (trip, stop) == ("t1", "s1")
            return seen

    monkeypatch.setattr(reminding, "buses", Live())
    bus = Bus("332", "Juhu", "Kurla Depot", None, at(25), None, False, 0, 0, "s1", "t1")
    reminding.remind([(bus, at(25))], None, None, CHAT, "en", NOW, Stations())
    text = message(monkeypatch, at(minutes), None)
    assert shown in text if shown else text == ""


def test_time_to_reach_the_station_counts(monkeypatch):
    text, _ = reminding.remind([(ride(60), at(35))], None, 10, CHAT, "en", NOW, Stations())
    assert "Reminder set for 2:25 PM" in plain(text)
    assert "You need to set off at 2:35 PM. I'll message you 10 min before that." in plain(text)
    assert "Set off in 10 min" in message(monkeypatch, at(25), None)


def test_reminders_set_before_this_layout_still_work():
    """They were saved with their texts, and "every" as a part of the line."""
    old = Leaving("metro", "Metro line 1, every 4 min", "Versova", "Andheri", at(25), at(25))
    text = plain(render.my_reminders([Reminder(CHAT, "en", at(15), 10, old)], NOW, "en"))
    assert "🚇 2:25 metro from Andheri\nMetro line 1 towards Versova\nevery 4 min\n" in text
    old = Leaving("train", "Central line (AC)", "Thane", "Dadar", at(25), at(25))
    text = plain(render.my_reminders([Reminder(CHAT, "en", at(15), 10, old)], NOW, "hi"))
    # The names were saved in English, so the words around them are too
    assert "🚆 2:25 Thane AC local from Dadar\nCentral line\n" in text


def test_nothing_readable_is_saved(chat):
    chat(said("Dadar", "Virar", time="14:25"))
    raw = reminders._path.read_bytes()
    assert not any(word in raw for word in (b"Dadar", b"Virar", b"chat"))
    assert Reminders(reminders._path, "another token").of(CHAT) == []
    assert reminders.of(CHAT) == []  # what nobody can read is deleted


def fake_telegram(calls: list, status: int = 200) -> Telegram:
    def respond(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path.split("/")[-1], json.loads(request.content)))
        ok = status == 200
        return httpx.Response(status, json={"ok": ok, "result": True, "description": "no"})

    return Telegram("1:x", httpx.AsyncClient(transport=httpx.MockTransport(respond)))


@pytest.mark.parametrize("status, left", [(200, 0), (403, 0), (500, 1)])
def test_it_is_deleted_once_sent(chat, monkeypatch, status, left):
    chat(said("Dadar", "Virar", time="14:25"))
    message(monkeypatch, NOW, None)  # no real RailRadar
    calls = []
    asyncio.run(channel.send_reminders(fake_telegram(calls, status), at(15)))
    assert calls[0][0] == "sendMessage" and calls[0][1]["chat_id"] == CHAT
    assert len(reminders.of(CHAT)) == left  # if Telegram is down, try again


@pytest.mark.parametrize("presser, left", [(CHAT, 0), (43, 1)])
def test_cancelling_only_works_for_your_own(chat, presser, left):
    chat(said("Dadar", "Virar", time="14:25"))
    [(label, reminder_id)] = chat.session.unset
    data = f"unset:en:{reminder_id}"
    others = [{"text": "other", "callback_data": "unset:en:other"}]
    keys = [[{"text": label, "callback_data": data}], others]
    press = {
        "id": "1",
        "data": data,
        "message": {
            "message_id": 5,
            "chat": {"id": presser, "type": "private"},
            "reply_markup": {"inline_keyboard": keys},
        },
    }
    calls = []
    asyncio.run(channel.handle_press(press, fake_telegram(calls), None, Sessions()))
    assert len(reminders.of(CHAT)) == left
    kept = dict(calls)["editMessageReplyMarkup"]["reply_markup"]["inline_keyboard"]
    assert kept == [others]


def test_the_bot_keeps_looking_for_reminders(monkeypatch):
    looked = []

    async def due(now):
        looked.append(now)
        raise ValueError  # must not end the loop

    async def run():
        task = asyncio.create_task(channel.keep_reminding(None))
        await asyncio.sleep(0.05)
        task.cancel()

    monkeypatch.setattr(channel, "due", due)
    monkeypatch.setattr(channel, "REMIND_SECONDS", 0.01)
    asyncio.run(run())
    assert len(looked) > 1


def test_a_reminder_goes_by_the_timetable_even_if_the_train_is_late_now(chat, monkeypatch):
    async def statuses(trains, now):
        return {t: Status("upcoming", "", 12, None) for t in trains}

    monkeypatch.setattr(orchestrator.railradar, "statuses", statuses)
    chat(said("Dadar", "Virar", "next_arrival"), leaves=(25,))
    # It may make up the time
    assert "Reminder set for 2:15 PM" in chat("remind", leaves=(25,))
