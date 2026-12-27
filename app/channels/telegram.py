"""Telegram bot: receive and send messages.

    uv run python -m app.channels.telegram

It asks Telegram for new messages, so it needs no public address. Only one program can do that for
a bot at a time: each teammate needs their own bot and token to run it on their own laptop.
"""

import asyncio
import logging
import sys
from contextlib import asynccontextmanager
from datetime import datetime
from secrets import token_hex

import httpx

from app import privacy
from app.channels.live_map import STOP, live_maps
from app.config import settings
from app.orchestrator import OnMap, answer, on_map, one_leg, share
from app.reminding import due
from app.replies import render
from app.replies.markup import bold, plain, to_html
from app.replies.render import directions, say
from app.sessions.limits import limits
from app.sessions.reminders import reminders
from app.sessions.store import Session, Sessions
from app.stops.landmarks import pin
from app.stops.resolver import Stations
from app.transit.otp import IST
from app.understanding.backups import Reader, bot_reader
from app.understanding.gemini import Audio
from app.understanding.schema import Query
from app.updates import forget_old_data, keep_updated, version

log = logging.getLogger(__name__)

API_URL = "https://api.telegram.org"
WAIT_SECONDS = 50  # how long Telegram holds a request open when there is nothing new
LONGEST_VOICE_NOTE = 60  # seconds
TYPING_SECONDS = 4  # Telegram hides "typing..." after 5
MAP = "map:"  # how the data of a button for a place starts
UNSET = "unset:"  # and of one that cancels a reminder
FOLLOW = "bus:"  # and of one that shows a bus on a live map
LEG = "leg:"  # and of one for a part of their day out
ROUTE = "https://www.google.com/maps/dir/"
SEND_LOCATION = "location"  # this one sends their location, so Telegram draws it as a keyboard
REMIND_SECONDS = 10  # how often to look for reminders to send
BUTTONS_IN_A_ROW = 2  # a third would cut the words off on a phone
# After the tickets: what they do next, then other trips, then other ways to go
BUTTON_ORDER = ("day", "remind", "later", "back", "auto", "bus", "train", "services")
FREE_BUTTONS = ("services",)  # a hospital or the police, however much they have asked already
# Label, and what Telegram sends us when it is pressed, or a link that it opens
Buttons = list[tuple[str, str]]
Reply = tuple[str, Buttons]

WELCOME = f"""👋 {bold("SafarSaathi")}
🚆 🚇 🚌 Mumbai • मुंबई

{bold("English")}
Ask me how to get around by train, metro or bus. Type it, or send a voice note.
“Dadar to Thane”

{bold("हिन्दी")}
ट्रेन, मेट्रो या बस से कहीं जाना हो, तो मुझसे पूछें। लिखकर या बोलकर।
“दादर से ठाणे”

{bold("मराठी")}
ट्रेन, मेट्रो किंवा बसने कुठे जायचे असेल, तर मला विचारा. लिहून किंवा बोलून.
“दादर ते ठाणे”

🔒 /privacy"""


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

    async def send_text(self, chat_id: int, text: str, buttons: Buttons = ()) -> None:
        extra = {"link_preview_options": {"is_disabled": True}}
        if any(data == SEND_LOCATION for _, data in buttons):
            keys = [[{"text": label, "request_location": True}] for label, _ in buttons]
            extra["reply_markup"] = {
                "keyboard": keys,
                "resize_keyboard": True,
                "one_time_keyboard": True,
            }
        elif buttons:
            # Places have long names, so each gets a row of its own
            alone = (MAP, UNSET, FOLLOW, LEG, ROUTE)
            places = [[_key(*one)] for one in buttons if one[1].startswith(alone)]
            keys = [_key(*one) for one in buttons if not one[1].startswith(alone)]
            rows = [keys[i : i + BUTTONS_IN_A_ROW] for i in range(0, len(keys), BUTTONS_IN_A_ROW)]
            rows = places + rows
            extra["reply_markup"] = {"inline_keyboard": rows}
        try:
            await self.call(
                "sendMessage", chat_id=chat_id, text=to_html(text), parse_mode="HTML", **extra
            )
        except TelegramError as error:
            if "can't parse entities" not in str(error):
                raise
            # Without bold and cards is better than no answer
            log.error("Telegram refused the formatting of a message")
            await self.call("sendMessage", chat_id=chat_id, text=plain(text), **extra)

    async def send_map(self, chat_id: int, place: OnMap, language: str) -> None:
        """Telegram's own map, with the place marked. It can't draw a route, so there is a button."""
        url = directions(place.lat, place.lon)
        await self.call(
            "sendVenue",
            chat_id=chat_id,
            latitude=place.lat,
            longitude=place.lon,
            title=place.title,
            address=place.kind,
            reply_markup={"inline_keyboard": [[{"text": say("directions", language), "url": url}]]},
        )

    async def download(self, voice: dict) -> Audio:
        path = (await self.call("getFile", file_id=voice["file_id"]))["file_path"]
        try:
            response = await self._client.get(f"{API_URL}/file/bot{self._token}/{path}")
        except httpx.HTTPError as error:
            raise TelegramError("download", None, type(error).__name__) from None
        if response.is_error:
            raise TelegramError("download", response.status_code, "could not fetch the voice note")
        return Audio(response.content, voice.get("mime_type", "audio/ogg"))


def _key(label: str, data: str) -> dict[str, str]:
    return {"text": label, "url" if data.startswith("https://") else "callback_data": data}


async def keep_typing(telegram: Telegram, chat: int) -> None:
    """Show "typing..." under the bot's name until cancelled."""
    while True:
        try:
            await telegram.call("sendChatAction", chat_id=chat, action="typing")
        except TelegramError as error:
            log.warning("%s", error)  # the answer matters more
        await asyncio.sleep(TYPING_SECONDS)


@asynccontextmanager
async def typing(telegram: Telegram, chat: int):
    task = asyncio.create_task(keep_typing(telegram, chat))
    try:
        yield
    finally:
        task.cancel()


def with_buttons(text: str, session: Session) -> Reply:
    session.reply_id = token_hex(4)
    language = session.question.language if session.question else "en"
    return text, [
        *((label, f"{MAP}{language}:{code}") for label, code in session.places),
        *((label, f"{UNSET}{language}:{one}") for label, one in session.unset),
        *((label, f"{FOLLOW}{language}:{code}") for label, code in session.live),
        *((label, _leg(code, language)) for label, code in session.legs),
        *render.ticket_buttons(session.tickets, language),
        *(
            (say(f"btn_{name}", language), f"{session.reply_id}:{name}")
            for name in BUTTON_ORDER
            if name in session.buttons
        ),
    ]


def _leg(code: str, language: str) -> str:
    return code if code.startswith(ROUTE) else f"{LEG}{language}:{code}"


async def reply_and_buttons(query: Query, stations: Stations, session: Session) -> Reply:
    return with_buttons(await answer(query, stations, session), session)


def spoken(message: dict, session: Session) -> str:
    """For a pin or a command, which have no words: the language of this chat, or their phone."""
    if session.question:
        return session.question.language
    phone = message["from"].get("language_code", "en")[:2]
    return phone if phone in ("hi", "mr") else "en"


async def reply_to(
    message: dict, telegram: Telegram, reader: Reader, stations: Stations, sessions: Sessions
) -> str | Reply:
    text, voice, chat = message.get("text"), message.get("voice"), message["chat"]["id"]
    if text and text.startswith("/start"):
        sessions.forget(chat)
        return WELCOME
    wish = privacy.wish(text) if text else None
    if wish:  # for everyone, and without sending it to Gemini
        what, language = wish
        session = sessions.get(chat)
        language = language or spoken(message, session)
        if what == "privacy":
            return render.privacy(language)
        async with typing(telegram, chat), session.lock:  # a question before it may set a reminder
            privacy.erase(session)
        return render.deleted(language)
    location = message.get("location")
    if not text and not voice and not location:
        return say("only_these", spoken(message, sessions.get(chat)))

    # Google may use what we send with the free key, so only our own team's messages may go there
    sender = message["from"]["id"]
    if sender not in settings.telegram_tester_ids:
        return f"This bot is still being tested. Your Telegram ID is {sender}."
    session = sessions.get(chat)
    if text and text.split()[0].split("@")[0].lower() == "/location":  # needs no Gemini
        async with session.lock:
            language = spoken(message, session)
            session.ask_where(language, datetime.now(IST))
        return say("share_tap", language), [(say("send_location", language), SEND_LOCATION)]
    if voice and voice["duration"] > LONGEST_VOICE_NOTE:
        return say("long_voice", spoken(message, session), n=LONGEST_VOICE_NOTE)
    if limit := limits.reached(sender):
        return say(limit, spoken(message, session), n=settings.questions_a_day)
    async with typing(telegram, chat), session.lock:  # wait for the question before it
        if location:
            # Never sent to Gemini, logged or saved
            title = message.get("venue", {}).get("title")
            spot = pin(location["latitude"], location["longitude"], title)
            return with_buttons(
                await share(spot, spoken(message, session), stations, session), session
            )
        content = await telegram.download(voice) if voice else text
        query = await reader.understand(content, session.context())
        return await reply_and_buttons(query, stations, session)


async def handle(
    message: dict, telegram: Telegram, reader: Reader, stations: Stations, sessions: Sessions
) -> None:
    if message["chat"]["type"] != "private":
        return
    chat = message["chat"]["id"]
    try:
        reply = await reply_to(message, telegram, reader, stations, sessions)
    except Exception as error:  # noqa: BLE001, one bad message must not stop the bot
        reply = failed(error, spoken(message, sessions.get(chat)))
    await send(telegram, chat, reply)


def failed(error: Exception, language: str) -> str:
    # The type only: the details can hold the user's words
    log.error("Could not answer a message: %s", type(error).__name__)
    return say("failed", language)


async def send(telegram: Telegram, chat: int, reply: str | Reply) -> None:
    text, buttons = (reply, ()) if isinstance(reply, str) else reply
    try:
        await telegram.send_text(chat, text, buttons)
    except TelegramError as error:
        log.error("Could not send a reply: %s", error)


async def handle_press(
    press: dict, telegram: Telegram, stations: Stations, sessions: Sessions
) -> None:
    """A button under one of our replies. It needs no Gemini: we know what each one means."""
    message = press.get("message")
    if not message or message["chat"]["type"] != "private":
        return
    chat = message["chat"]["id"]
    if press.get("data", "").startswith(MAP):
        await show_map(press, telegram, stations)
        return
    if press.get("data", "").startswith(UNSET):
        await cancel_reminder(press, telegram)
        return
    if press.get("data", "").startswith(FOLLOW):
        await follow_bus(press, telegram)
        return
    if press.get("data", "").startswith(STOP):
        await stop_following(press, telegram)
        return
    if press.get("data", "").startswith(LEG):
        await show_leg(press, telegram, stations, sessions)
        return
    reply_id, _, button = press.get("data", "").partition(":")
    session = sessions.get(chat)
    async with session.lock:
        fresh = reply_id == session.reply_id and button in session.buttons
        language = session.question.language if session.question else "en"
        limit = limits.reached(chat) if fresh and button not in FREE_BUTTONS else None
        try:
            # Telegram shows the button as busy until it gets this
            note = {} if fresh else {"text": say("old_button", language)}
            if limit:
                note = {"text": plain(say(limit, language, n=settings.questions_a_day))}
            await telegram.call("answerCallbackQuery", callback_query_id=press["id"], **note)
            if limit:
                return  # the buttons stay, to be pressed later
            # No reply_markup takes the buttons away, so nothing is asked twice
            await telegram.call(
                "editMessageReplyMarkup", chat_id=chat, message_id=message["message_id"]
            )
        except TelegramError as error:
            log.warning("%s", error)  # the answer matters more
        if limit or not fresh:
            return
        async with typing(telegram, chat):
            try:
                reply = await reply_and_buttons(session.press(button), stations, session)
            except Exception as error:  # noqa: BLE001, one bad press must not stop the bot
                reply = failed(error, language)
    await send(telegram, chat, reply)


async def show_map(press: dict, telegram: Telegram, stations: Stations) -> None:
    """The buttons stay, so they can look at one place after another."""
    language, _, code = press["data"].removeprefix(MAP).partition(":")
    language = language if language in ("en", "hi", "mr") else "en"
    place = on_map(code, language, stations)
    try:
        note = {} if place else {"text": say("old_button", language)}
        await telegram.call("answerCallbackQuery", callback_query_id=press["id"], **note)
        if place:
            await telegram.send_map(press["message"]["chat"]["id"], place, language)
    except TelegramError as error:
        log.error("Could not show a map: %s", error)


def _language_and(press: dict, prefix: str) -> tuple[str, str]:
    language, _, rest = press["data"].removeprefix(prefix).partition(":")
    return (language if language in ("en", "hi", "mr") else "en"), rest


async def follow_bus(press: dict, telegram: Telegram) -> None:
    """The buttons stay, so they can look at another bus."""
    language, code = _language_and(press, FOLLOW)
    trip, _, stop = code.partition(":")
    chat = press["message"]["chat"]["id"]
    try:
        await telegram.call("answerCallbackQuery", callback_query_id=press["id"])
        if problem := await live_maps.start(telegram, chat, trip, stop, language):
            await send(telegram, chat, problem)
    except TelegramError as error:
        log.error("Could not show a bus: %s", error)


async def stop_following(press: dict, telegram: Telegram) -> None:
    language, _ = _language_and(press, STOP)
    message, chat = press["message"], press["message"]["chat"]["id"]
    running = live_maps.stop(chat)
    try:
        text = say("map_ended", language)
        await telegram.call("answerCallbackQuery", callback_query_id=press["id"], text=text)
        if not running:  # the bot was restarted since
            await telegram.call(
                "editMessageReplyMarkup", chat_id=chat, message_id=message["message_id"]
            )
    except TelegramError as error:
        log.warning("%s", error)


async def show_leg(press: dict, telegram: Telegram, stations: Stations, sessions: Sessions) -> None:
    """The buttons stay, so they can open one part of the day after another."""
    language, code = _language_and(press, LEG)
    chat = press["message"]["chat"]["id"]
    session = sessions.get(chat)
    limit = limits.reached(chat)
    note = {"text": plain(say(limit, language, n=settings.questions_a_day))} if limit else {}
    try:
        await telegram.call("answerCallbackQuery", callback_query_id=press["id"], **note)
    except TelegramError as error:
        log.warning("%s", error)  # the answer matters more
    if limit:
        return
    async with session.lock, typing(telegram, chat):
        try:
            text = await one_leg(code, language, stations, session)
            reply = with_buttons(text, session) if text else say("old_button", language)
        except Exception as error:  # noqa: BLE001, one bad press must not stop the bot
            reply = failed(error, language)
    await send(telegram, chat, reply)


async def cancel_reminder(press: dict, telegram: Telegram) -> None:
    """Works however old the message is. The buttons for their other reminders stay."""
    language, _, reminder_id = press["data"].removeprefix(UNSET).partition(":")
    language = language if language in ("en", "hi", "mr") else "en"
    message, chat = press["message"], press["message"]["chat"]["id"]
    mine = any(reminder.id == reminder_id for reminder in reminders.of(chat))
    if mine:
        reminders.remove(reminder_id)
    rows = message.get("reply_markup", {}).get("inline_keyboard", [])
    rows = [row for row in rows if all(key.get("callback_data") != press["data"] for key in row)]
    text = say("reminder_off" if mine else "old_reminder", language)
    try:
        await telegram.call("answerCallbackQuery", callback_query_id=press["id"], text=text)
        await telegram.call(
            "editMessageReplyMarkup",
            chat_id=chat,
            message_id=message["message_id"],
            reply_markup={"inline_keyboard": rows},
        )
    except TelegramError as error:
        log.warning("%s", error)
    if mine:
        await send(telegram, chat, text)


async def send_reminders(telegram: Telegram, now: datetime) -> None:
    for reminder, text in await due(now):
        if reminder.id not in {one.id for one in reminders.of(reminder.chat)}:
            continue  # deleted while we looked for delays
        try:
            await telegram.send_text(reminder.chat, text)
        except TelegramError as error:
            log.error("Could not send a reminder: %s", error)
            if error.status not in (400, 403):  # they blocked us, or left
                continue  # try again soon
        reminders.remove(reminder.id)


async def keep_reminding(telegram: Telegram) -> None:
    while True:
        try:
            await send_reminders(telegram, datetime.now(IST))
        except Exception as error:  # noqa: BLE001, one bad reminder must not stop the rest
            log.error("Could not look for reminders: %s", type(error).__name__)
        await asyncio.sleep(REMIND_SECONDS)


async def set_menu(telegram: Telegram) -> None:
    """The commands Telegram shows next to the message box, in the language of each phone."""
    for language in ("en", "hi", "mr"):
        commands = [
            {"command": name, "description": say(f"menu_{name}", language)}
            for name in ("location", "privacy", "delete")
        ]
        extra = {} if language == "en" else {"language_code": language}  # English for the rest
        try:
            await telegram.call("setMyCommands", commands=commands, **extra)
        except TelegramError as error:
            log.warning("%s", error)


async def tell_team(telegram: Telegram, text: str) -> None:
    for chat in settings.telegram_tester_ids:
        try:
            await telegram.send_text(chat, text)
        except TelegramError as error:
            log.warning("Could not warn a teammate: %s", error)


async def poll(telegram: Telegram, reader: Reader, stations: Stations) -> None:
    offset, running, sessions = 0, set(), Sessions()
    loaded = version()
    while True:
        sessions.tidy()
        limits.tidy()
        try:
            updates = await telegram.call(
                "getUpdates",
                offset=offset,
                timeout=WAIT_SECONDS,
                allowed_updates=["message", "callback_query"],
            )
        except TelegramError as error:
            if error.status in (401, 404):
                raise
            log.warning("%s. Trying again in 5 seconds", error)
            await asyncio.sleep(5)
            continue
        if not running and version() != loaded:  # never halfway through an answer
            loaded = version()
            forget_old_data()
            stations = await asyncio.to_thread(Stations)
            log.info("Loaded new timetables")
        for update in updates:
            offset = update["update_id"] + 1  # tells Telegram we have this one
            if "message" in update:
                work = handle(update["message"], telegram, reader, stations, sessions)
            elif "callback_query" in update:
                work = handle_press(update["callback_query"], telegram, stations, sessions)
            else:
                continue
            # In the background, so one slow answer doesn't hold up everyone else
            task = asyncio.create_task(work)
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
            await set_menu(telegram)
            reader = bot_reader()
            names = [backup.name for backup in reader.backups]
            log.info("Backups for Gemini: %s", ", ".join(names) or "none")
            beside = [
                asyncio.create_task(keep_reminding(telegram)),
                asyncio.create_task(keep_updated(lambda text: tell_team(telegram, text))),
            ]
            try:
                await poll(telegram, reader, stations)
            finally:
                for task in beside:
                    task.cancel()
        except TelegramError as error:
            hint = " Check TELEGRAM_TOKEN in .env" if error.status in (401, 404) else ""
            sys.exit(f"Telegram refused: {error}.{hint}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
