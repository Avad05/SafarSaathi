import asyncio
import json
import logging

import httpx
import pytest

from app.channels import telegram as channel
from app.channels.telegram import Telegram, TelegramError, handle, poll
from app.config import settings
from app.understanding.gemini import Audio
from app.understanding.schema import Query

TOKEN = "123:secret-token"
TESTER = 42


class FakeGemini:
    def __init__(self, error: Exception | None = None):
        self.asked = []
        self.error = error

    async def understand(self, message):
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
            time={"type": "now", "value": None},
            follow_up=False,
        )


@pytest.fixture(autouse=True)
def testers(monkeypatch):
    monkeypatch.setattr(settings, "telegram_testers", f"{TESTER}, 43")

    async def fake_answer(query, stations):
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
    asyncio.run(handle(message(**kwargs), fake_telegram(sent), gemini, None))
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


def test_pin_is_recognised():
    assert ask(FakeGemini(), location={"latitude": 19.1, "longitude": 72.8}) == [
        "Pin received: 19.1, 72.8"
    ]


def test_groups_are_ignored():
    assert ask(FakeGemini(), chat="group", text="hello") == []


def test_failure_apologises_without_logging_the_message(caplog):
    [reply] = ask(FakeGemini(ValueError("private words")), text="private words")
    assert reply.startswith("Sorry")
    assert "private words" not in caplog.text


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
