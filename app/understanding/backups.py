"""Backups for when Gemini is slow or fails: Groq, then OpenRouter.

They get the same instructions and must return the same Query, so the rest of the bot can't tell
which one read a message. Groq doesn't keep messages by default, and we only let OpenRouter use
companies that don't store them.
"""

import asyncio
import logging

import httpx

from app.config import settings
from app.understanding.check import not_said, only_said, said
from app.understanding.gemini import Audio, Gemini
from app.understanding.prompt import FOLLOW_UP, SYSTEM
from app.understanding.schema import Query

log = logging.getLogger(__name__)

GROQ_URL = "https://api.groq.com/openai/v1"
# gpt-oss-120b lost a place in 1 of 4 short Hindi "via" questions. These two did not
GROQ_MODEL = "qwen/qwen3.8-27b"
GROQ_VOICE_MODEL = "whisper-large-v3"
OPENROUTER_URL = "https://openrouter.ai/api/v1"
OPENROUTER_MODEL = "google/gemma-4-31b-it"

DEADLINE_SECONDS = 8
# Gemini usually answers in about 1 second. After this long, ask the next one too
PATIENCE_SECONDS = 3
VOICE_PATIENCE_SECONDS = 5
TRIPS = ("next_arrival", "plan_trip", "set_reminder")  # these usually name two places

# Whisper copies the spelling it sees here. To be tuned with real recordings
PLACES = "Andheri, Kanjurmarg, Ghatkopar, Vashi, CSMT, अंधेरी, दादर, ठाणे, चर्चगेट, कुर्ला, पनवेल"

# Without this they sometimes took "Dadar to Thane by train" for Hindi, and lost a place in short
# "via" questions
EXTRA_HELP = """
Language, once more: place names say nothing about it. Look only at the other words. "to", "from",
"by", "next" and "when" are en, so "Sion to Kurla by metro" is en. Romanised Hindi has words like
se, kaise, kab, ke liye. Romanised Marathi has words like la, varun, kasa, konti, pasun.

Day, once more: "tomorrow", "kal", "कल", "udya" and "उद्या" are "day":"tomorrow". "Sunday ko",
"रविवार को" and "रविवारी" are "day":"sunday". Never leave a day out if they named one.

One more example

दादर से पनवेल कुर्ला होकर
{"heard":null,"language":"hi","intent":"plan_trip","origin":"दादर","destination":"पनवेल",\
"via":"कुर्ला","mode":"any","route":null,"time":{"type":"now","value":null},"follow_up":false}
"""


class BackupFailed(Exception):
    """Says only which one and why, never what the user wrote."""


def _schema() -> dict:
    """Our Query, with the one extra rule these services ask for: no other fields."""
    schema = Query.model_json_schema()
    for part in (schema, *schema.get("$defs", {}).values()):
        if part.get("type") == "object":
            part["additionalProperties"] = False
    return schema


class Backup:
    def __init__(self, name: str, url: str, key: str, model: str, voice_model=None, **extra):
        self.name, self.model, self.voice_model = name, model, voice_model
        self._extra = extra
        self._client = httpx.AsyncClient(
            base_url=url, headers={"Authorization": f"Bearer {key}"}, timeout=DEADLINE_SECONDS
        )

    async def understand(self, message: str | Audio, context: str | None = None) -> Query:
        async with asyncio.timeout(DEADLINE_SECONDS):
            heard = None
            if isinstance(message, Audio):
                message = heard = await self._transcribe(message)
            content = f"{context}\nNew message: {message}" if context else message
            instructions = SYSTEM + EXTRA_HELP + (f"\n{FOLLOW_UP}" if context else "")
            body = await self._post(
                "/chat/completions",
                json={
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": instructions},
                        {"role": "user", "content": content},
                    ],
                    "response_format": {
                        "type": "json_schema",
                        "json_schema": {
                            "name": "query",
                            "schema": _schema(),
                        },
                    },
                    "max_completion_tokens": 500,  # they reserve this much of our allowance
                    **self._extra,
                },
            )
            query = Query.model_validate_json(body["choices"][0]["message"]["content"] or "")
            return query.model_copy(update={"heard": heard})

    async def _transcribe(self, audio: Audio) -> str:
        kind = audio.mime_type.split("/")[-1]
        body = await self._post(
            "/audio/transcriptions",
            files={"file": (f"voice.{kind}", audio.data, audio.mime_type)},
            data={"model": self.voice_model, "prompt": PLACES, "temperature": "0"},
        )
        return body["text"].strip()

    async def _post(self, path: str, **request) -> dict:
        try:
            response = await self._client.post(path, **request)
            body = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise BackupFailed(f"{self.name}: {type(error).__name__}") from None
        # OpenRouter can report a failure inside a reply that looks fine
        if response.is_error or "error" in body:
            code = response.status_code if response.is_error else body["error"].get("code")
            raise BackupFailed(f"{self.name}: status {code}")
        return body


def groq(key: str, model: str = GROQ_MODEL) -> Backup:
    return Backup("Groq", GROQ_URL, key, model, GROQ_VOICE_MODEL, reasoning_effort="none")


def openrouter(key: str, model: str = OPENROUTER_MODEL) -> Backup:
    return Backup(
        "OpenRouter",
        OPENROUTER_URL,
        key,
        model,
        provider={"require_parameters": True, "data_collection": "deny", "zdr": True},
    )


class Reader:
    """Asks Gemini. If it fails or takes too long, asks the backups too: the first answer wins.

    An answer with a place nobody said does not count. If there is no better one, that place is
    left out, so the bot asks for it instead of answering about the wrong one.
    """

    def __init__(self, gemini: Gemini, *backups: Backup):
        self.gemini, self.backups = gemini, backups

    async def understand(self, message: str | Audio, context: str | None = None) -> Query:
        query = await self._first_answer(message, context)
        lost = query.intent in TRIPS and not (query.origin and query.destination)
        if isinstance(message, Audio) and lost and query.heard:
            query = await self._read_again(query, context)
        return query

    async def _read_again(self, query: Query, context: str | None) -> Query:
        """Listening and understanding at once, Gemini can write "Kanjurmarg to Diva" and then
        leave out Diva. Reading its own words as a typed message finds it."""
        try:
            async with asyncio.timeout(VOICE_PATIENCE_SECONDS):
                again = await self._first_answer(query.heard, context)
        except Exception as error:  # noqa: BLE001, what we have is better than nothing
            log.warning("Could not read a voice note again (%s)", type(error).__name__)
            return query
        found = {}
        for end in ("origin", "destination"):
            known, now = getattr(query, end), getattr(again, end)
            if known and not (now and said(known, now)):
                return query  # they disagree, so the second may be a guess
            if now and not known:
                found[end] = now
        if not found or again.intent not in TRIPS:
            return query
        log.info("Found a missing place by reading a voice note again")
        return query.model_copy(update=found | {"intent": again.intent})

    async def _first_answer(self, message: str | Audio, context: str | None) -> Query:
        voice = isinstance(message, Audio)
        patience = VOICE_PATIENCE_SECONDS if voice else PATIENCE_SECONDS
        waiting = [("Gemini", self.gemini)]
        waiting += [(b.name, b) for b in self.backups if b.voice_model or not voice]
        running: dict[asyncio.Task, str] = {}
        problem: BaseException | None = None
        doubtful: Query | None = None
        try:
            while waiting or running:
                if waiting:
                    name, service = waiting.pop(0)
                    running[asyncio.create_task(service.understand(message, context))] = name
                done, _ = await asyncio.wait(
                    running,
                    timeout=patience if waiting else None,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in [t for t in running if t in done]:
                    name = running.pop(task)
                    if not task.exception():
                        query = task.result()
                        text = f"{context or ''} {query.heard if voice else message}"
                        if wrong := not_said(query, text):
                            log.warning("%s named a place that nobody said", name)
                            doubtful = doubtful or _without(query, wrong, text)
                            continue
                        if name != "Gemini":
                            log.warning("%s answered instead of Gemini", name)
                        return query
                    problem = task.exception()
                    # The type only: the details can hold the user's words
                    reason = (
                        problem if isinstance(problem, BackupFailed) else type(problem).__name__
                    )
                    log.warning("%s could not read a message (%s)", name, reason)
            if doubtful:
                return doubtful
            raise problem
        finally:
            for task in running:
                task.cancel()


def _without(query: Query, places: list[str], text: str) -> Query:
    """The bot then asks for them. For the next train it would not ask where to, but show all."""
    changes = dict.fromkeys(places) | {"stops": only_said(query, text)}
    if "destination" in places and query.intent == "next_arrival":
        changes["intent"] = "plan_trip"
    return query.model_copy(update=changes)


def bot_reader() -> Reader:
    """Gemini, with a backup for each key that is in .env."""
    backups = []
    if settings.groq_api_key:
        backups.append(groq(settings.groq_api_key))
    if settings.openrouter_api_key:
        backups.append(openrouter(settings.openrouter_api_key))
    return Reader(Gemini(settings.gemini_free_key), *backups)
