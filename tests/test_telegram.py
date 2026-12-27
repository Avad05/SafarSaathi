import asyncio
import json
import logging

import httpx
import pytest

from app.channels import telegram as channel
from app.channels.telegram import Telegram, TelegramError, handle, poll
from app.config import settings
from app.replies.markup import bold, card, to_html
from app.replies.render import TEXT, say
from app.sessions.store import Session, Sessions
from app.stops.landmarks import PIN
from app.understanding.gemini import Audio
from app.understanding.schema import Query

TOKEN = "123:secret-token"
TESTER = 42


class FakeGemini:
    def __init__(self, error: Exception | None = None):
        self.asked = []
        self.error = error

    async def understand(self, message, context=None):
        self.asked.append(message)
        if self.error:
            raise self.error
        return Query(
            heard="Dadar to Thane" if isinstance(message, Audio) else None,
            language="en",
            intent="next_arrival",
            origin="Dadar",
            destination="Thane",
            mode="train",
            route=None,
            via=None,
            time={"type": "now", "value": None},
            follow_up=False,
        )


@pytest.fixture(autouse=True)
def testers(monkeypatch):
    monkeypatch.setattr(settings, "telegram_testers", f"{TESTER}, 43")

    async def fake_answer(query, stations, session):
        return f"{query.heard}: {query.origin} to {query.destination}"

    monkeypatch.setattr(channel, "answer", fake_answer)


def fake_telegram(sent: list, updates: list | None = None) -> Telegram:
    def respond(request: httpx.Request) -> httpx.Response:
        method = request.url.path.split("/")[-1]
        if request.url.path.startswith("/file/"):
            return httpx.Response(200, content=b"voice")
        params = json.loads(request.content)
        if method == "getFile":
            return httpx.Response(200, json={"ok": True, "result": {"file_path": "voice/1.oga"}})
        if method == "getUpdates":
            sent.append(params["offset"])
            if not updates:
                return httpx.Response(401, json={"ok": False, "description": "Unauthorized"})
            return httpx.Response(200, json={"ok": True, "result": updates.pop(0)})
        if method == "sendMessage":
            sent.append(params["text"])
        return httpx.Response(200, json={"ok": True, "result": True})

    return Telegram(TOKEN, httpx.AsyncClient(transport=httpx.MockTransport(respond)))


def message(sender: int = TESTER, chat: str = "private", **content) -> dict:
    return {"from": {"id": sender}, "chat": {"id": sender, "type": chat}, **content}


def ask(gemini: FakeGemini, **kwargs) -> list[str]:
    sent = []
    asyncio.run(handle(message(**kwargs), fake_telegram(sent), gemini, None, Sessions()))
    return sent


def test_typed_question_is_understood():
    gemini = FakeGemini()
    [reply] = ask(gemini, text="next train from Dadar to Thane")
    assert gemini.asked == ["next train from Dadar to Thane"]
    assert reply == "None: Dadar to Thane"


def test_voice_note_reaches_gemini():
    gemini = FakeGemini()
    [reply] = ask(gemini, voice={"file_id": "1", "duration": 4, "mime_type": "audio/ogg"})
    assert gemini.asked == [Audio(b"voice", "audio/ogg")]
    assert reply == "Dadar to Thane: Dadar to Thane"


def test_strangers_never_reach_gemini():
    gemini = FakeGemini()
    [reply] = ask(gemini, sender=99, text="next train")
    assert gemini.asked == []
    assert "Your Telegram ID is 99" in reply


def test_long_voice_notes_are_refused():
    gemini = FakeGemini()
    [reply] = ask(gemini, voice={"file_id": "1", "duration": 61})
    assert gemini.asked == []
    assert "under 60 seconds" in reply


def test_a_pin_never_reaches_gemini_or_the_log(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    shared = []

    async def fake_share(pin, language, stations, session):
        shared.append((pin.lat, pin.lon, pin.name("en"), language))
        return "Near you"

    monkeypatch.setattr(channel, "share", fake_share)
    gemini = FakeGemini()
    here = {"latitude": 19.1234, "longitude": 72.8765}
    assert ask(gemini, location=here) == ["Near you"]
    assert ask(gemini, location=here, venue={"title": "Phoenix"}) == ["Near you"]
    assert [name for *_, name, _ in shared] == ["Your location", "Phoenix"]
    assert gemini.asked == [] and "19.1234" not in caplog.text


@pytest.mark.parametrize("asked_before", [False, True])
def test_the_location_command_asks_with_one_button(monkeypatch, asked_before):
    calls, sessions, gemini, shared = [], Sessions(), FakeGemini(), []

    def respond(request):
        calls.append((request.url.path.split("/")[-1], json.loads(request.content)))
        return httpx.Response(200, json={"ok": True, "result": True})

    async def fake_answer(query, stations, session, now=None):
        shared.append((query.intent, query.origin, session.question.destination))
        return "an answer"

    monkeypatch.setattr("app.orchestrator.answer", fake_answer)
    telegram = Telegram(TOKEN, httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    session = sessions.get(TESTER)
    if asked_before:  # "How do I get to Thane?" "Where are you starting from?"
        session.question = asyncio.run(gemini.understand("x"))
        session.ask_for("origin")
        gemini.asked.clear()

    def send(**content):
        asyncio.run(handle(message(**content), telegram, gemini, None, sessions))

    send(text="/location@SafarSaathiBot")
    keyboard = calls[-1][1]["reply_markup"]
    assert keyboard["keyboard"] == [[{"text": "📍 Send my location", "request_location": True}]]
    assert keyboard["one_time_keyboard"]
    send(location={"latitude": 19.1, "longitude": 72.8})
    trip = ("next_arrival", PIN, "Thane")
    assert shared == [trip if asked_before else ("nearest_stop", PIN, None)]
    assert gemini.asked == []


def test_strangers_pins_are_not_looked_up(monkeypatch):
    monkeypatch.setattr(channel, "share", None)
    [reply] = ask(FakeGemini(), sender=99, location={"latitude": 19.1, "longitude": 72.8})
    assert "Your Telegram ID is 99" in reply


def test_groups_are_ignored():
    assert ask(FakeGemini(), chat="group", text="hello") == []


def test_failure_apologises_without_logging_the_message(caplog):
    [reply] = ask(FakeGemini(ValueError("private words")), text="private words")
    assert reply == to_html(say("failed", "en"))
    assert "private words" not in caplog.text


def test_problems_are_explained_in_the_language_of_the_phone():
    def reply(gemini, **content) -> str:
        sent, asked = [], message(**content)
        asked["from"]["language_code"] = "mr"
        asyncio.run(handle(asked, fake_telegram(sent), gemini, None, Sessions()))
        return sent[0]

    long = {"file_id": "1", "duration": 61}
    assert reply(FakeGemini(ValueError()), text="x") == to_html(say("failed", "mr"))
    assert reply(FakeGemini(), voice=long) == to_html(say("long_voice", "mr", n=60))
    assert reply(FakeGemini(), sticker={}) == to_html(say("only_these", "mr"))


def test_the_welcome_is_in_three_languages():
    [text] = ask(FakeGemini(), text="/start")
    for word in ("<b>English</b>", "<b>हिन्दी</b>", "<b>मराठी</b>", "/privacy"):
        assert word in text
    assert "\x01" not in text


def test_poll_confirms_updates_and_stops_on_a_bad_token(caplog):
    caplog.set_level(logging.INFO, "app")
    sent = []
    updates = [[{"update_id": 7, "message": message(text="/start")}]]
    with pytest.raises(TelegramError) as error:
        asyncio.run(poll(fake_telegram(sent, updates), FakeGemini(), None))
    assert [item for item in sent if isinstance(item, int)] == [0, 8]
    assert TOKEN not in str(error.value) + caplog.text


def test_network_errors_do_not_reveal_the_token():
    def fail(request):
        raise httpx.ConnectError(f"cannot reach {request.url}")

    telegram = Telegram(TOKEN, httpx.AsyncClient(transport=httpx.MockTransport(fail)))
    with pytest.raises(TelegramError) as error:
        asyncio.run(telegram.call("getMe"))
    assert TOKEN not in str(error.value)


@pytest.mark.parametrize("error", [None, ValueError("no")])
@pytest.mark.parametrize("typing_works", [True, False])
def test_typing_shows_until_the_answer_and_then_stops(monkeypatch, error, typing_works):
    monkeypatch.setattr(channel, "TYPING_SECONDS", 0.02)
    calls = []

    def respond(request):
        method = request.url.path.split("/")[-1]
        calls.append(method)
        if method == "sendChatAction" and not typing_works:
            return httpx.Response(500, json={"ok": False, "description": "busy"})
        return httpx.Response(200, json={"ok": True, "result": True})

    class SlowGemini(FakeGemini):
        async def understand(self, message, context=None):
            await asyncio.sleep(0.2)
            return await super().understand(message, context)

    async def run():
        telegram = Telegram(TOKEN, httpx.AsyncClient(transport=httpx.MockTransport(respond)))
        await handle(message(text="next train"), telegram, SlowGemini(error), None, Sessions())
        await asyncio.sleep(0.1)

    asyncio.run(run())
    assert calls.count("sendChatAction") >= 3
    assert calls[-1] == "sendMessage"
    assert calls.count("sendMessage") == 1


def press(data: str, chat: str = "private") -> dict:
    shown = {"message_id": 5, "chat": {"id": TESTER, "type": chat}}
    return {"id": "9", "from": {"id": TESTER}, "data": data, "message": shown}


@pytest.fixture
def chat(monkeypatch):
    """One chat with a bot that offers two buttons. Records every call to Telegram."""
    calls, answered, sessions = [], [], Sessions()

    async def answer(query, stations, session):
        session.question = query if query.origin else session.question
        session.buttons = ["later", "back", "bus"]
        answered.append(query)
        return "\x01Dadar & Thane\x03"

    def respond(request):
        calls.append((request.url.path.split("/")[-1], json.loads(request.content)))
        return httpx.Response(200, json={"ok": True, "result": True})

    monkeypatch.setattr(channel, "answer", answer)
    telegram = Telegram(TOKEN, httpx.AsyncClient(transport=httpx.MockTransport(respond)))

    async def send(*presses, text="next train"):
        calls.clear()
        if text:
            await handle(message(text=text), telegram, FakeGemini(), None, sessions)
        await asyncio.gather(*(channel.handle_press(p, telegram, None, sessions) for p in presses))
        return [c for c in calls if c[0] != "sendChatAction"]

    return send, answered, sessions


def labels(sent: dict) -> list[list[str]]:
    return [[b["text"] for b in row] for row in sent["reply_markup"]["inline_keyboard"]]


def test_replies_are_formatted_and_have_buttons(chat):
    send, _, sessions = chat
    [(method, sent)] = asyncio.run(send())
    assert method == "sendMessage"
    assert (sent["text"], sent["parse_mode"]) == ("<b>Dadar &amp; Thane</b>", "HTML")
    assert labels(sent) == [["⏩ Later times", "↩️ Way back"], ["🚌 By bus"]]
    data = sent["reply_markup"]["inline_keyboard"][0][1]["callback_data"]
    assert data == f"{sessions.get(TESTER).reply_id}:back"


@pytest.mark.parametrize(
    "problem, sent", [("can't parse entities: bad tag", 2), ("message is too long", 1)]
)
def test_if_telegram_refuses_the_formatting_the_words_still_arrive(caplog, problem, sent):
    calls = []

    def respond(request):
        calls.append(json.loads(request.content))
        if "parse_mode" in calls[-1]:
            body = {"ok": False, "description": f"Bad Request: {problem}"}
            return httpx.Response(400, json=body)
        return httpx.Response(200, json={"ok": True, "result": True})

    telegram = Telegram(TOKEN, httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    reply = f"{bold('Dadar & Thane')}\n{card('Next trains')}"
    asyncio.run(channel.send(telegram, TESTER, (reply, [("Way back", "x:back")])))
    assert len(calls) == sent
    if sent == 2:
        assert calls[1]["text"] == "Dadar & Thane\nNext trains"
        assert calls[1]["reply_markup"] == calls[0]["reply_markup"]
    assert "Dadar" not in caplog.text


def test_buttons_are_always_in_the_same_place():
    """Whatever put them there first, so that people find them without reading."""
    session = Session(buttons=["later", "back", "auto", "bus", "remind"], tickets=["train"])
    buttons = [label for label, _ in channel.with_buttons("a trip", session)[1]]
    names = ("ticket", "remind", "later", "back", "auto", "bus")
    assert buttons == [say(f"btn_{name}", "en") for name in names]
    every = {key.removeprefix("btn_") for key in TEXT["en"] if key.startswith("btn_")}
    assert every - {"cancel", "directions", "ticket", "where", "stop_map", "follow"} == set(
        channel.BUTTON_ORDER
    )


def test_pressing_a_button_answers_once(chat):
    send, answered, sessions = chat

    async def run():
        await send()
        data = f"{sessions.get(TESTER).reply_id}:later"
        return await send(press(data), press(data), text=None)  # pressed twice, quickly

    calls = asyncio.run(run())
    assert [m for m, _ in calls].count("sendMessage") == 1
    assert len(answered) == 2 and answered[1].time.type == "later"
    first, second = [p for m, p in calls if m == "answerCallbackQuery"]
    assert "text" not in first and "older question" in second["text"]
    edits = [p for m, p in calls if m == "editMessageReplyMarkup"]
    assert edits[0] == {"chat_id": TESTER, "message_id": 5}  # the buttons go away


@pytest.mark.parametrize("data", ["old:later", "None:later", "", "later"])
def test_old_and_strange_buttons_do_nothing(chat, data):
    send, answered, _ = chat
    calls = asyncio.run(send(press(data), text=None))
    assert answered == []
    assert "sendMessage" not in [m for m, _ in calls]
    assert calls[0][0] == "answerCallbackQuery"


def test_a_button_that_was_not_offered_is_refused(chat):
    send, answered, sessions = chat

    async def run():
        await send()
        await send(press(f"{sessions.get(TESTER).reply_id}:train"), text=None)

    asyncio.run(run())
    assert len(answered) == 1


def test_buttons_in_groups_are_ignored(chat):
    send, _, _ = chat
    assert asyncio.run(send(press("x:later", chat="group"), text=None)) == []


def test_poll_asks_for_button_presses_and_handles_them(monkeypatch):
    pressed, asked = [], []

    async def fake_press(press, *args):
        pressed.append(press["data"])

    def respond(request):
        asked.append(json.loads(request.content))
        if len(asked) > 1:
            return httpx.Response(401, json={"ok": False, "description": "Unauthorized"})
        updates = [{"update_id": 1, "callback_query": press("a:later")}, {"update_id": 2}]
        return httpx.Response(200, json={"ok": True, "result": updates})

    monkeypatch.setattr(channel, "handle_press", fake_press)
    telegram = Telegram(TOKEN, httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    with pytest.raises(TelegramError):
        asyncio.run(poll(telegram, FakeGemini(), None))
    assert pressed == ["a:later"]
    assert asked[0]["allowed_updates"] == ["message", "callback_query"]
    assert asked[1]["offset"] == 3


def test_a_place_is_sent_as_a_map_with_directions(monkeypatch):
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path.split("/")[-1], json.loads(request.content)))
        return httpx.Response(200, json={"ok": True, "result": True})

    telegram = Telegram(TOKEN, httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    monkeypatch.setattr(
        channel, "on_map", lambda *_: channel.OnMap("City Hospital", "Hospital", 19.1, 72.8)
    )
    press = {
        "id": "1",
        "data": "map:en:hospital:19.1,72.8",
        "message": {"message_id": 5, "chat": {"id": TESTER, "type": "private"}},
    }
    asyncio.run(channel.handle_press(press, telegram, None, Sessions()))
    assert [method for method, _ in calls] == ["answerCallbackQuery", "sendVenue"]
    sent = calls[1][1]
    assert (sent["title"], sent["latitude"]) == ("City Hospital", 19.1)
    [[button]] = sent["reply_markup"]["inline_keyboard"]
    assert button["url"].endswith("destination=19.1,72.8")
