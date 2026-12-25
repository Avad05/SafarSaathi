import asyncio
import json
import logging

import httpx
import pytest

from app.understanding import backups
from app.understanding.backups import BackupFailed, Reader, groq, openrouter
from app.understanding.check import said
from app.understanding.gemini import Audio
from app.understanding.schema import Query

ANSWER = {
    "heard": None,
    "language": "en",
    "intent": "next_arrival",
    "origin": "Dadar",
    "destination": "Thane",
    "via": None,
    "mode": "train",
    "route": None,
    "time": {"type": "now", "value": None},
    "follow_up": False,
}


MESSAGE = "private words from Gemini, Groq or OpenRouter to Thane"


class Service:
    """Answers with its own name as the origin, after `wait` seconds, or fails."""

    def __init__(self, name, wait=0.0, error=None, voice=True, says=None):
        self.name, self.wait, self.error = name, wait, error
        self.says = says
        self.voice_model = "whisper" if voice else None
        self.asked = self.cancelled = 0

    async def understand(self, message, context=None):
        self.asked += 1
        try:
            await asyncio.sleep(self.wait)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        if self.error:
            raise self.error
        heard = MESSAGE if isinstance(message, Audio) else None
        return Query(**ANSWER | {"origin": self.says or self.name, "heard": heard})


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(backups, "PATIENCE_SECONDS", 0.05)
    monkeypatch.setattr(backups, "VOICE_PATIENCE_SECONDS", 0.05)


def who_answers(*services, message=MESSAGE) -> str:
    async def ask():
        query = await Reader(*services).understand(message)
        await asyncio.sleep(0)  # let the cancelled ones finish
        return query.origin

    return asyncio.run(ask())


def test_backups_are_left_alone_when_gemini_is_quick():
    gemini, second = Service("Gemini"), Service("Groq")
    assert who_answers(gemini, second) == "Gemini"
    assert second.asked == 0


def test_a_slow_gemini_is_overtaken():
    gemini, second, third = Service("Gemini", 2), Service("Groq"), Service("OpenRouter")
    assert who_answers(gemini, second, third) == "Groq"
    assert (gemini.cancelled, third.asked) == (1, 0)


def test_a_slow_gemini_can_still_win():
    assert who_answers(Service("Gemini", 0.08), Service("Groq", 2)) == "Gemini"


def test_failures_move_on_at_once(monkeypatch, caplog):
    monkeypatch.setattr(backups, "PATIENCE_SECONDS", 60)
    gemini = Service("Gemini", error=ValueError("private words"))
    second = Service("Groq", error=BackupFailed("Groq: status 429"))
    with caplog.at_level(logging.INFO):
        assert who_answers(gemini, second, Service("OpenRouter")) == "OpenRouter"
    assert "Gemini could not read a message (ValueError)" in caplog.text
    assert "status 429" in caplog.text
    assert "private words" not in caplog.text


def test_everything_failing_is_an_error():
    with pytest.raises(TimeoutError):
        who_answers(Service("Gemini", error=ValueError()), Service("Groq", error=TimeoutError()))
    with pytest.raises(ValueError):
        who_answers(Service("Gemini", error=ValueError()))


def test_voice_notes_skip_backups_that_cannot_hear():
    broken, deaf = Service("Gemini", error=ValueError()), Service("OpenRouter", voice=False)
    assert who_answers(broken, deaf, Service("Groq"), message=Audio(b"voice")) == "Groq"
    assert deaf.asked == 0


def answering(backup, *replies):
    """Replace the network. Returns the requests that were made."""
    requests, replies = [], list(replies)

    def reply(request):
        requests.append(request)
        return replies.pop(0)

    backup._client = httpx.AsyncClient(
        base_url="https://example.test", transport=httpx.MockTransport(reply)
    )
    return requests


def chat(answer=None):
    content = json.dumps(ANSWER) if answer is None else answer
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def test_typed_message_with_the_previous_question():
    backup = groq("key")
    requests = answering(backup, chat())
    query = asyncio.run(backup.understand("and back?", 'Previous question: {"Thane", "Dadar"}'))
    assert (query.origin, query.heard) == ("Dadar", None)
    sent = json.loads(requests[0].content)
    assert sent["messages"][1]["content"].endswith("\nNew message: and back?")
    assert "Follow-ups:" in sent["messages"][0]["content"]
    assert "place names say nothing" in sent["messages"][0]["content"]
    schema = sent["response_format"]["json_schema"]["schema"]
    assert schema["additionalProperties"] is False
    assert schema["$defs"]["When"]["additionalProperties"] is False


def test_voice_note_is_written_out_first():
    backup = groq("key")
    requests = answering(backup, httpx.Response(200, json={"text": " Dadar to Thane "}), chat())
    query = asyncio.run(backup.understand(Audio(b"voice")))
    assert query.heard == "Dadar to Thane"
    assert requests[0].url.path == "/audio/transcriptions"
    assert json.loads(requests[1].content)["messages"][1]["content"] == "Dadar to Thane"


def test_openrouter_may_only_use_companies_that_keep_nothing():
    backup = openrouter("key")
    requests = answering(backup, chat())
    asyncio.run(backup.understand("Dadar to Thane"))
    provider = json.loads(requests[0].content)["provider"]
    assert provider == {"require_parameters": True, "data_collection": "deny", "zdr": True}


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(429, json={"error": {"message": "private words"}}),
        httpx.Response(200, json={"error": {"code": 502, "message": "private words"}}),
        httpx.Response(200, text="private words"),
    ],
)
def test_refusals_never_repeat_the_message(reply):
    backup = groq("key")
    answering(backup, reply)
    with pytest.raises(BackupFailed) as error:
        asyncio.run(backup.understand("private words"))
    assert "private words" not in str(error.value)


def test_only_services_with_a_key_are_used(monkeypatch):
    monkeypatch.setattr(backups.settings, "gemini_free_key", "key")
    monkeypatch.setattr(backups.settings, "groq_api_key", "")
    monkeypatch.setattr(backups.settings, "openrouter_api_key", "key")
    assert [b.name for b in backups.bot_reader().backups] == ["OpenRouter"]


def test_a_made_up_place_is_not_an_answer(monkeypatch, caplog):
    monkeypatch.setattr(backups, "PATIENCE_SECONDS", 60)
    assert who_answers(Service("Gemini", says="कृसनी"), Service("Groq")) == "Groq"
    assert "Gemini named a place that nobody said" in caplog.text
    assert "कृसनी" not in caplog.text


def test_with_nothing_better_the_made_up_place_is_left_out():
    assert who_answers(Service("Gemini", says="Pune"), Service("Groq", says="Goa")) is None
    assert who_answers(Service("Gemini", says="Pune"), Service("Groq", error=ValueError())) is None


def test_places_in_a_voice_note_are_checked_with_what_was_heard():
    voice = Audio(b"voice")
    assert who_answers(Service("Gemini", says="Pune"), Service("Groq"), message=voice) == "Groq"


HEARD = "पुडजी ट्रेन कांजुरमार्ग ते दिवा गदियाए।"  # a real one, about Diva


class Ears:
    """Loses places when it listens, but reads well."""

    voice_model = "whisper"
    name = "Gemini"

    def __init__(self, listens, reads=None):
        self.listens, self.reads, self.asked = listens, reads, []

    async def understand(self, message, context=None):
        self.asked.append(message)
        if isinstance(message, Audio):
            return Query(**ANSWER | {"heard": HEARD} | self.listens)
        if not self.reads:
            raise ValueError
        return Query(**ANSWER | self.reads)


BOTH = {"origin": "कांजुरमार्ग", "destination": "दिवा"}


@pytest.mark.parametrize(
    "listens, reads, expected",
    [
        (BOTH | {"destination": None}, BOTH, ("कांजुरमार्ग", "दिवा")),
        (BOTH | {"origin": None}, BOTH, ("कांजुरमार्ग", "दिवा")),
        # They only named one, or the second reading fails: as it was
        (BOTH | {"destination": None}, BOTH | {"destination": None}, ("कांजुरमार्ग", None)),
        (BOTH | {"destination": None}, None, ("कांजुरमार्ग", None)),
        # They disagree about the place that was heard
        (BOTH | {"destination": None}, {"origin": None, "destination": "कांजुरमार्ग"}, ("कांजुरमार्ग", None)),
    ],
)  # fmt: skip
def test_a_place_lost_while_listening_is_found_by_reading(listens, reads, expected):
    ears = Ears(listens, reads)
    query = asyncio.run(Reader(ears).understand(Audio(b"voice")))
    assert (query.origin, query.destination) == expected
    assert query.heard == HEARD and ears.asked[1] == HEARD


@pytest.mark.parametrize("listens", [BOTH, {"origin": None, "destination": None, "intent": "help"}])
def test_a_voice_note_is_read_again_only_if_a_place_is_missing(listens):
    ears = Ears(listens)
    asyncio.run(Reader(ears).understand(Audio(b"voice")))
    assert len(ears.asked) == 1


def test_the_bot_asks_for_a_destination_it_does_not_trust():
    """Without one, the next train would be a list of all trains, as if they had asked for it."""
    ears = Ears({}, BOTH | {"destination": "Pune"})
    query = asyncio.run(Reader(ears).understand(HEARD))
    assert (query.origin, query.destination, query.intent) == ("कांजुरमार्ग", None, "plan_trip")


@pytest.mark.parametrize(
    ("place", "message", "expected"),
    [
        ("कुर्ला", "कुर्ल्याहून ठाणे मार्गे पनवेलला", True),
        ("ठाणे", "दादरहून ठाण्याला पुढची लोकल", True),
        ("दादर", "Sion hospital la dadar pasun konti bus jate", True),
        ("Kurla", "कुर्ल्याहून पनवेलला", True),
        ("CSMT", "सीएसएमटी से जुहू बीच", True),
        ("Andheri", "Antheri to Dadar", True),
        ("Gateway of India", "गेटवे ऑफ इंडिया कैसे जाऊँ", True),
        ("Kanjur Marg", "from kanjurmarg", True),
        ("Kanjurmarg", "kanjur marg to vashi", True),
        ("BKC", "bkc jana hai", True),
        ("my location", 'Previous question: {"origin":"my location"} and back?', True),
        ("कृसनी", "सीएसएमटी से जुहू बीच बस से जाने में कितना टाइम लगेगा", False),
        ("Kanpur Marg", "कांजुरमार्ग से वाशी", False),
        ("Andheri", "and back?", False),
        ("Pune", "Dadar to Thane", False),
        ("", "Dadar to Thane", False),
    ],
)
def test_whether_a_place_was_said(place, message, expected):
    assert said(place, message) == expected
