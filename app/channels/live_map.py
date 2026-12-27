"""A bus on Telegram's own map, moving as it moves, with where it is and when it comes below.

One at a time for each chat. Nothing is kept but the task that moves it."""

import asyncio
import logging
from datetime import datetime, timedelta

from app.replies import render
from app.replies.markup import to_html
from app.replies.render import say
from app.transit.buses import NoBusData, Sighting, buses
from app.transit.otp import IST

log = logging.getLogger(__name__)

STOP = "stop-map:"  # how the data of the button that ends it starts
EVERY_SECONDS = 30  # the feed asks for no more than this
LASTS = timedelta(minutes=30)
MISSES = 4  # in a row, before we say that we lost the bus


class LiveMaps:
    def __init__(self):
        self._running: dict[int, asyncio.Task] = {}

    async def start(self, telegram, chat: int, trip: str, stop: str, language: str) -> str | None:
        """Show the bus and keep moving it, or say why we can't."""
        seen = await _look(trip, stop)
        if not seen:
            return say("bus_passed" if await _has_passed(trip, stop) else "bus_lost", language)
        self.stop(chat)
        where = await telegram.call(
            "sendLocation",
            chat_id=chat,
            latitude=seen.lat,
            longitude=seen.lon,
            live_period=int(LASTS.total_seconds()) + 60,
            heading=seen.heading or 360,  # Telegram takes 1 to 360
        )
        text = _text(seen, language)
        below = await telegram.call(
            "sendMessage", chat_id=chat, **_message(text, language, running=True)
        )
        ids = where["message_id"], below["message_id"]
        task = asyncio.create_task(self._move(telegram, chat, ids, seen, text, language))
        self._running[chat] = task
        task.add_done_callback(lambda done: self._forget(chat, done))
        return None

    def stop(self, chat: int) -> bool:
        task = self._running.pop(chat, None)
        return bool(task and task.cancel())

    def _forget(self, chat: int, task: asyncio.Task) -> None:
        if self._running.get(chat) is task:
            del self._running[chat]

    async def _move(
        self, telegram, chat: int, ids: tuple[int, int], seen: Sighting, text: str, language: str
    ) -> None:
        map_id, text_id = ids
        trip, stop = seen.trip, seen.stop_id
        ends, misses, last = datetime.now(IST) + LASTS, 0, say("map_ended", language)
        try:
            while datetime.now(IST) < ends:
                await asyncio.sleep(EVERY_SECONDS)
                now_seen = await _look(trip, stop)
                if not now_seen:
                    misses += 1  # the feed can have a gap
                    # At the end of its route it leaves the feed, so there we can't tell
                    near = seen.left is not None and seen.left <= 1
                    if await _has_passed(trip, stop) or (misses == MISSES and near):
                        last = say("bus_passed", language)
                        break
                    if misses == MISSES:
                        last = say("bus_lost", language)
                        break
                    continue
                misses = 0
                if (now_seen.lat, now_seen.lon) != (seen.lat, seen.lon):
                    await _try(
                        telegram,
                        "editMessageLiveLocation",
                        chat_id=chat,
                        message_id=map_id,
                        latitude=now_seen.lat,
                        longitude=now_seen.lon,
                        heading=now_seen.heading or 360,
                    )
                seen, new = now_seen, _text(now_seen, language)
                if new != text:
                    text = new
                    message = _message(text, language, running=True)
                    await _try(
                        telegram, "editMessageText", chat_id=chat, message_id=text_id, **message
                    )
        finally:
            # Also when they press stop, or follow another bus
            await _try(telegram, "stopMessageLiveLocation", chat_id=chat, message_id=map_id)
            message = _message(last, language, running=False)
            await _try(telegram, "editMessageText", chat_id=chat, message_id=text_id, **message)


async def _look(trip: str, stop: str) -> Sighting | None:
    try:
        return await buses.track(trip, stop, datetime.now(IST))
    except NoBusData:
        return None


async def _has_passed(trip: str, stop: str) -> bool:
    known, time = await buses.live(trip, stop)
    return known and not time


def _text(seen: Sighting, language: str) -> str:
    where = render.whereabouts([seen], datetime.now(IST), language)
    return f"{where}\n\n{say('map_moves', language)}"


def _message(text: str, language: str, running: bool) -> dict:
    keys = [[{"text": say("btn_stop_map", language), "callback_data": f"{STOP}{language}"}]]
    return {
        "text": to_html(text),
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
        "reply_markup": {"inline_keyboard": keys if running else []},
    }


async def _try(telegram, method: str, **params) -> None:
    from app.channels.telegram import TelegramError

    try:
        await telegram.call(method, **params)
    except TelegramError as error:
        if "not modified" not in str(error):
            log.warning("%s", error)  # the next one may work


live_maps = LiveMaps()
