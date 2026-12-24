import asyncio
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.understanding import gemini
from app.understanding.gemini import Audio, Gemini

ANSWER = """{"heard": null, "language": "mr", "intent": "next_arrival", "origin": "अंधेरी",
"destination": "चर्चगेट", "mode": "train", "route": null, "via": null, "time": {"type": "now", "value": null},
"follow_up": false}"""


def fake_gemini(create) -> Gemini:
    """A Gemini whose network call is replaced by `create`."""
    fake = Gemini("not-a-real-key")
    fake._client = SimpleNamespace(aio=SimpleNamespace(interactions=SimpleNamespace(create=create)))
    return fake


def test_reply_becomes_a_query_and_nothing_is_stored():
    requests = []

    async def create(**request):
        requests.append(request)
        return SimpleNamespace(output_text=ANSWER)

    query = asyncio.run(fake_gemini(create).understand("अंधेरीहून चर्चगेटला जायचंय"))
    assert (query.origin, query.destination, query.mode) == ("अंधेरी", "चर्चगेट", "train")
    assert requests[0]["store"] is False


def test_voice_note_is_sent_as_audio():
    requests = []

    async def create(**request):
        requests.append(request)
        return SimpleNamespace(output_text=ANSWER.replace("null", '"अंधेरीहून चर्चगेट"', 1))

    query = asyncio.run(fake_gemini(create).understand(Audio(b"voice")))
    assert query.heard == "अंधेरीहून चर्चगेट"
    assert requests[0]["input"] == [
        {"type": "audio", "data": "dm9pY2U=", "mime_type": "audio/ogg"},
    ]


def test_voice_note_without_a_transcript_is_rejected():
    async def create(**request):
        return SimpleNamespace(output_text=ANSWER)

    with pytest.raises(ValidationError):
        asyncio.run(fake_gemini(create).understand(Audio(b"voice")))


def test_slow_reply_is_abandoned(monkeypatch):
    monkeypatch.setattr(gemini, "DEADLINE_SECONDS", 0.05)

    async def create(**request):
        await asyncio.sleep(5)

    with pytest.raises(TimeoutError):
        asyncio.run(fake_gemini(create).understand("hello"))


def test_previous_question_goes_with_typed_and_spoken_messages():
    requests = []

    async def create(**request):
        requests.append(request)
        return SimpleNamespace(output_text=ANSWER.replace("null", '"आणि मेट्रोने?"', 1))

    fake = fake_gemini(create)
    asyncio.run(fake.understand("आणि मेट्रोने?", "Previous question: {}"))
    asyncio.run(fake.understand(Audio(b"voice"), "Previous question: {}"))
    typed, spoken = (request["input"] for request in requests)
    assert typed == "Previous question: {}\nNew message: आणि मेट्रोने?"
    assert spoken[0]["text"].startswith("Previous question: {}")
    assert spoken[1]["type"] == "audio"
