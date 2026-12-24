"""Telegram bot: receive and send messages.

    uv run python -m app.channels.telegram

It asks Telegram for new messages, so it needs no public address. Only one program can do that for
a bot at a time: each teammate needs their own bot and token to run it on their own laptop.
"""

import asyncio
import logging
import sys

import httpx

from app.config import settings
from app.orchestrator import answer
from app.stops.resolver import Stations
from app.understanding.gemini import Audio, Gemini

log = logging.getLogger(__name__)

API_URL = "https://api.telegram.org"
WAIT_SECONDS = 50  # how long Telegram holds a request open when there is nothing new
LONGEST_VOICE_NOTE = 60  # seconds

WELCOME = """Hello! I'm SafarSaathi. Ask me about trains or the metro in Mumbai, typed or by voice.

नमस्ते! मुंबई की ट्रेन या मेट्रो के बारे में लिखकर या बोलकर पूछें।

नमस्कार! मुंबईतील ट्रेन किंवा मेट्रोबद्दल लिहून किंवा बोलून विचारा.

“Dadar to Thane” • “दादर से ठाणे” • “दादर ते ठाणे”"""


class TelegramError(Exception):
    """What Telegram said went wrong. Never includes the address, because that holds our token."""

    def __init__(self, method: str, status: int | None, description: str):
        super().__init__(f"{method}: {description}")
        self.status = status


class Telegram:
    def __init__(self, token: str, client: httpx.AsyncClient):
        self._token = token
        self._client = client

    async def call(self, method: str, **params):
        try:
            response = await self._client.post(f"{API_URL}/bot{self._token}/{method}", json=params)
            body = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise TelegramError(method, None, type(error).__name__) from None
        if not body.get("ok"):
            raise TelegramError(method, response.status_code, body.get("description", "no reason"))
        return body["result"]

    async def send_text(self, chat_id: int, text: str) -> None:
        await self.call("sendMessage", chat_id=chat_id, text=text)

    async def download(self, voice: dict) -> Audio:
        path = (await self.call("getFile", file_id=voice["file_id"]))["file_path"]
        try:
            response = await self._client.get(f"{API_URL}/file/bot{self._token}/{path}")
        except httpx.HTTPError as error:
            raise TelegramError("download", None, type(error).__name__) from None
        if response.is_error:
            raise TelegramError("download", response.status_code, "could not fetch the voice note")
        return Audio(response.content, voice.get("mime_type", "audio/ogg"))


async def reply_to(message: dict, telegram: Telegram, gemini: Gemini, stations: Stations) -> str:
    text, voice = message.get("text"), message.get("voice")
    if text and text.startswith("/start"):
        return WELCOME
    if pin := message.get("location"):
        return f"Pin received: {pin['latitude']}, {pin['longitude']}"
    if not text and not voice:
        return "I can read text, voice notes and location pins."

    # Google may use what we send with the free key, so only our own team's messages may go there
    sender = message["from"]["id"]
    if sender not in settings.telegram_tester_ids:
        return f"This bot is still being tested. Your Telegram ID is {sender}."
    if voice and voice["duration"] > LONGEST_VOICE_NOTE:
        return f"Please keep voice notes under {LONGEST_VOICE_NOTE} seconds."

    await telegram.call("sendChatAction", chat_id=message["chat"]["id"], action="typing")
    query = await gemini.understand(await telegram.download(voice) if voice else text)
    return await answer(query, stations)


async def handle(message: dict, telegram: Telegram, gemini: Gemini, stations: Stations) -> None:
    if message["chat"]["type"] != "private":
        return
    try:
        reply = await reply_to(message, telegram, gemini, stations)
    except Exception as error:  # noqa: BLE001, one bad message must not stop the bot
        # The type only: the details can hold the user's words
        log.error("Could not answer a message: %s", type(error).__name__)
        reply = "Sorry, that didn't work. Please try again."
    try:
        await telegram.send_text(message["chat"]["id"], reply)
    except TelegramError as error:
        log.error("Could not send a reply: %s", error)


async def poll(telegram: Telegram, gemini: Gemini, stations: Stations) -> None:
    offset, running = 0, set()
    while True:
        try:
            updates = await telegram.call(
                "getUpdates", offset=offset, timeout=WAIT_SECONDS, allowed_updates=["message"]
            )
        except TelegramError as error:
            if error.status in (401, 404):
                raise
            log.warning("%s. Trying again in 5 seconds", error)
            await asyncio.sleep(5)
            continue
        for update in updates:
            offset = update["update_id"] + 1  # tells Telegram we have this one
            if "message" in update:
                # In the background, so one slow answer doesn't hold up everyone else
                task = asyncio.create_task(handle(update["message"], telegram, gemini, stations))
                running.add(task)
                task.add_done_callback(running.discard)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs addresses, which hold our token
    if not settings.telegram_token:
        sys.exit("TELEGRAM_TOKEN is empty in .env")
    if not settings.gemini_free_key:
        sys.exit("GEMINI_FREE_KEY is empty in .env")
    try:
        stations = Stations()
    except ValueError:
        sys.exit("No station names yet. Run: uv run python -m pipeline.download")
    async with httpx.AsyncClient(timeout=WAIT_SECONDS + 10) as client:
        telegram = Telegram(settings.telegram_token, client)
        try:
            bot = await telegram.call("getMe")
            log.info("Running as @%s. Press Ctrl+C to stop", bot["username"])
            if not settings.telegram_tester_ids:
                log.warning("TELEGRAM_TESTERS is empty, so nobody's questions will be answered")
            await poll(telegram, Gemini(settings.gemini_free_key), stations)
        except TelegramError as error:
            hint = " Check TELEGRAM_TOKEN in .env" if error.status in (401, 404) else ""
            sys.exit(f"Telegram refused: {error}.{hint}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
