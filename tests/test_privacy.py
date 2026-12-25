"""The privacy notice, "delete my data" and the limit for each person."""

import asyncio
import json
from datetime import datetime, timedelta

import httpx
import pytest

from app import privacy
from app.channels import telegram as channel
from app.channels.telegram import Telegram, handle, handle_press
from app.config import settings
from app.orchestrator import answer
from app.replies import render
from app.replies.markup import plain, to_html
from app.replies.render import TEXT, say
from app.sessions import limits as limits_module
from app.sessions import store
from app.sessions.limits import Limits
from app.sessions.reminders import Leaving, Reminder, reminders
from app.sessions.store import Session, Sessions
from app.stops.landmarks import pin
from app.transit.otp import IST
from app.understanding.schema import Query

ME, OTHER, STRANGER = 42, 43, 99
NOW = datetime(2026, 12, 25, 14, 0, tzinfo=IST)


def query(**changes) -> Query:
    fields = {"heard": None, "language": "en", "intent": "next_arrival", "origin": "Dadar"}
    fields |= {"destination": "Thane", "via": None, "mode": "train", "route": None}
    fields |= {"time": {"type": "now", "value": None}, "follow_up": False}
    return Query(**fields | changes)


class FakeReader:
    def __init__(self):
        self.asked = []

    async def understand(self, message, context=None):
        self.asked.append(message)
        return query()


def save_reminder(chat: int) -> None:
    at = NOW + timedelta(hours=1)
    train = Leaving("train", "Central line", "Thane", "Dadar", at, at)
    reminders.add(Reminder(chat, "en", at, 10, train))


class Bot:
    """Records what is sent. `ask` returns the texts, without bold marks."""

    def __init__(self):
        self.calls, self.reader, self.sessions = [], FakeReader(), Sessions()
        transport = httpx.MockTransport(self._respond)
        self.telegram = Telegram("1:x", httpx.AsyncClient(transport=transport))

    def _respond(self, request):
        self.calls.append((request.url.path.split("/")[-1], json.loads(request.content)))
        return httpx.Response(200, json={"ok": True, "result": True})

    async def send(self, sender: int = ME, phone: str = "en", **content) -> list[str]:
        self.calls.clear()
        person = {"id": sender, "language_code": phone}
        message = {"from": person, "chat": {"id": sender, "type": "private"}, **content}
        await handle(message, self.telegram, self.reader, None, self.sessions)
        return [sent["text"] for method, sent in self.calls if method == "sendMessage"]

    def ask(self, text: str, **who) -> str:
        [reply] = asyncio.run(self.send(text=text, **who))
        return reply


@pytest.fixture
def bot(monkeypatch):
    monkeypatch.setattr(settings, "telegram_testers", f"{ME},{OTHER}")

    async def fake_answer(query, stations, session):
        session.question, session.buttons = query, ["later", "services"]
        return "an answer"

    monkeypatch.setattr(channel, "answer", fake_answer)
    return Bot()


@pytest.mark.parametrize(
    "text, expected",
    [
        ("/privacy", ("privacy", None)),
        ("/privacy@SafarSaathiBot", ("privacy", None)),
        ("/delete", ("delete", None)),
        ("Delete my data!", ("delete", "en")),
        ("मेरा डेटा हटाओ।", ("delete", "hi")),
        ("माझा डेटा हटवा", ("delete", "mr")),
        ("delete my reminders", None),
        ("Dadar to Thane", None),
        ("/start", None),
    ],
)
def test_words_we_know_without_an_ai(text, expected):
    assert privacy.wish(text) == expected


@pytest.mark.parametrize("sender", [ME, STRANGER])
@pytest.mark.parametrize("text", ["/privacy", "/delete", "delete my data"])
def test_they_work_for_everyone_and_reach_no_ai(bot, sender, text):
    reply = bot.ask(text, sender=sender)
    assert "/delete" in reply or "I have deleted" in reply
    assert bot.reader.asked == []


def test_the_notice_is_in_the_language_of_the_chat_or_the_phone(bot):
    assert "तुमची गोपनीयता" in bot.ask("/privacy", phone="mr")
    bot.sessions.get(ME).question = query(language="hi")
    assert "आपकी गोपनीयता" in bot.ask("/privacy")
    assert "Your privacy" in bot.ask("/privacy", sender=OTHER, phone="fr")


def test_deleting_removes_everything_of_theirs_and_nothing_of_others(bot):
    for chat in (ME, OTHER):
        save_reminder(chat)
        bot.sessions.get(chat).question = query()
    mine = bot.sessions.get(ME)
    mine.share(pin(19.1, 72.8), NOW)
    bot.ask("/delete")
    assert reminders.of(ME) == [] and len(reminders.of(OTHER)) == 1
    assert (mine.question, mine.pin, mine.pin_time) == (None, None, None)
    assert bot.sessions.get(OTHER).question


def test_clearing_resets_every_field_but_who_it_is():
    session = Session(chat=ME, used=5.0)
    lock = session.lock
    session.question, session.trains, session.reply_id = query(), [("a", "b")], "x"
    session.clear()
    assert session == Session(chat=ME, used=5.0, lock=lock)


def test_deleting_waits_for_a_question_that_is_being_answered(bot, monkeypatch):
    async def slow(query, stations, session):
        await asyncio.sleep(0.05)
        save_reminder(ME)
        session.question = query
        return "an answer"

    monkeypatch.setattr(channel, "answer", slow)

    async def run():
        first = asyncio.create_task(bot.send(text="remind me"))
        await asyncio.sleep(0.01)
        await bot.send(text="/delete")
        await first

    asyncio.run(run())
    assert reminders.of(ME) == [] and bot.sessions.get(ME).question is None


def test_a_reminder_deleted_at_the_last_moment_is_not_sent(bot, monkeypatch):
    save_reminder(ME)

    async def due(now):
        found = [(reminder, "Leaves in 10 min") for reminder in reminders.of(ME)]
        reminders.forget(ME)  # while it looked for delays
        return found

    monkeypatch.setattr(channel, "due", due)
    asyncio.run(channel.send_reminders(bot.telegram, NOW))
    assert bot.calls == []


@pytest.mark.parametrize("language", TEXT)
def test_other_wordings_come_from_gemini(language):
    session = Session(chat=ME, question=query(), missing="origin")
    save_reminder(ME)
    asked = query(intent="privacy", language=language, origin=None, destination=None)
    assert asyncio.run(answer(asked, None, session, NOW)) == render.privacy(language)
    assert len(reminders.of(ME)) == 1
    asked = asked.model_copy(update={"intent": "delete_data", "follow_up": True})
    assert asyncio.run(answer(asked, None, session, NOW)) == render.deleted(language)
    assert reminders.of(ME) == [] and session.question is None


@pytest.mark.parametrize("language", TEXT)
def test_the_notice_names_everyone_who_gets_their_words(language):
    text = plain(render.privacy(language))
    for name in ("Google", "Groq", "OpenRouter", "/delete"):
        assert name in text
    assert str(store.KEEP_SECONDS // 60) in text
    assert len(text) < 1500


def test_a_chat_is_forgotten_even_if_nobody_writes(monkeypatch):
    sessions, clock = Sessions(), [1000.0]
    monkeypatch.setattr(store.time, "monotonic", lambda: clock[0])
    sessions.get(ME)
    clock[0] += store.KEEP_SECONDS + 1
    sessions.tidy()
    assert sessions._sessions == {}


@pytest.fixture
def small_limits(monkeypatch):
    monkeypatch.setattr(settings, "questions_a_minute", 2)
    monkeypatch.setattr(settings, "questions_a_day", 3)


def test_limits(monkeypatch, small_limits):
    seconds, today = [1000.0], [NOW]

    class FakeDatetime:
        @staticmethod
        def now(zone):
            return today[0]

    monkeypatch.setattr(limits_module.time, "monotonic", lambda: seconds[0])
    monkeypatch.setattr(limits_module, "datetime", FakeDatetime)
    count = Limits()
    assert [count.reached(ME) for _ in range(3)] == [None, None, "slow_down"]
    assert count.reached(OTHER) is None  # each has their own
    seconds[0] += 61
    assert [count.reached(ME) for _ in range(2)] == [None, "enough_today"]
    today[0] += timedelta(days=1)
    seconds[0] += 61
    assert count.reached(ME) is None
    seconds[0] += 61
    today[0] += timedelta(days=1)
    count.tidy()
    assert not count._today and not count._latest  # nothing is kept about them


def test_over_the_limit_nothing_is_sent_to_an_ai(bot, small_limits):
    replies = [bot.ask("Dadar to Thane") for _ in range(3)]
    assert replies == ["an answer", "an answer", to_html(say("slow_down", "en"))]
    assert len(bot.reader.asked) == 2
    assert "Your privacy" in bot.ask("/privacy")  # these still work
    bot.ask("/delete")
    # and are no way around it
    assert bot.ask("Dadar to Thane") == to_html(say("slow_down", "en"))


def test_buttons_count_but_a_hospital_is_always_shown(bot, small_limits):
    bot.ask("Dadar to Thane")
    bot.ask("Dadar to Thane")

    def press(button):
        bot.calls.clear()
        data = f"{bot.sessions.get(ME).reply_id}:{button}"
        chat = {"id": ME, "type": "private"}
        pressed = {"id": "1", "data": data, "message": {"message_id": 5, "chat": chat}}
        asyncio.run(handle_press(pressed, bot.telegram, None, bot.sessions))
        return [method for method, _ in bot.calls if method != "sendChatAction"], bot.calls[0][1]

    methods, note = press("later")
    assert methods == ["answerCallbackQuery"]  # the buttons stay, for later
    assert note["text"] == plain(say("slow_down", "en"))
    assert press("services")[0][-1] == "sendMessage"


@pytest.mark.parametrize("language", TEXT)
def test_telegram_accepts_the_short_texts(language):
    assert len(plain(say("enough_today", language, n=100))) <= 200  # the most a popup can hold
    assert len(plain(say("slow_down", language))) <= 200


def test_the_menu_is_in_every_language(bot):
    asyncio.run(channel.set_menu(bot.telegram))
    assert [method for method, _ in bot.calls] == ["setMyCommands"] * 3
    assert [sent.get("language_code") for _, sent in bot.calls] == [None, "hi", "mr"]
    assert [c["command"] for c in bot.calls[0][1]["commands"]] == [
        "location", "privacy", "delete",
    ]  # fmt: skip
