"""Set a reminder for a departure, and write the message when it is time. Every channel uses this."""

import logging
from datetime import datetime, timedelta

from app.replies import render
from app.replies.render import clock, say
from app.sessions.reminders import MOST, Reminder, reminders
from app.transit.alerts import alerts
from app.transit.buses import Bus, buses
from app.transit.otp import Departure, Ride
from app.transit.railradar import railradar

log = logging.getLogger(__name__)

BEFORE = 10  # minutes, unless they say
LONGEST_BEFORE = 180
# A bus can be ahead of its timetable, so start looking at the live feed this much sooner
LOOK_EARLY = timedelta(minutes=15)
FAR_OFF = timedelta(minutes=20)  # not the train they meant
Shown = list[tuple[Ride | Departure | Bus, datetime]]  # what leaves, and when to set off for it


def can_remind(shown: Shown) -> bool:
    """Not for a metro that only comes every few minutes."""
    return any(not getattr(what, "every", None) for what, _ in shown)


def first_in_time(shown: Shown, before: int, now: datetime):
    """The first one there is still time to remind them of."""
    for what, set_off in shown:
        fixed = not getattr(what, "every", None)
        if fixed and set_off - timedelta(minutes=before) > now + timedelta(minutes=1):
            return what, set_off
    return None


def nearest(shown: Shown, asked: datetime) -> tuple[Ride | Departure | Bus, datetime] | None:
    return min(shown, key=lambda one: abs(one[0].departs - asked), default=None)


def remind(
    shown: Shown,
    asked: datetime | None,
    before: int | None,
    chat: int,
    language: str,
    now: datetime,
    stations,
) -> tuple[str, str | None]:
    """The reply, and the ID of the reminder if there is one. `asked` is the time they named."""
    before = min(max(BEFORE if before is None else before, 0), LONGEST_BEFORE)
    chosen = nearest(shown, asked) if asked else first_in_time(shown, before, now)
    if not chosen:
        often = shown[0][0] if getattr(shown[0][0], "every", None) else None
        if often:
            return say("metro_often", language, n=often.every), None
        chosen = shown[0]
    what, set_off = chosen
    note = []
    if asked and f"{asked:%H:%M}" != f"{what.departs:%H:%M}":
        times = {"asked": clock(asked, language), "t": clock(what.departs, language)}
        if abs(what.departs - asked) > FAR_OFF:
            return say("none_then", language, **times), None
        note = [say("nearest_time", language, **times)]
    at = set_off - timedelta(minutes=before)
    if at <= now:
        left = max(0, int((set_off - now).total_seconds() // 60))
        return say("too_soon", language, t=clock(what.departs, language), n=left), None
    if len(reminders.of(chat)) >= MOST:
        return say("too_many", language, n=MOST), None
    reminder = Reminder(
        chat, language, at, before, render.leaving(what, set_off, stations, language)
    )
    reminder_id = reminders.add(reminder)
    return "\n\n".join([*note, render.reminder_set(reminder, now)]), reminder_id


async def due(now: datetime) -> list[tuple[Reminder, str]]:
    """The reminders to send now, each with its message. The caller removes them once sent."""
    ready = []
    for reminder in reminders.until(now + LOOK_EARLY):
        what, status, gone = reminder.what, None, False
        departs, live = what.departs, False
        if what.kind == "bus":
            seen, time = await buses.live(what.trip, what.stop)
            gone, live = seen and (time is None or time < now - timedelta(minutes=1)), bool(time)
            departs = time or departs
        early = max(timedelta(0), what.departs - departs)
        if reminder.at - early > now and not gone:
            continue
        if what.kind == "train":
            # Only now, because the number of requests is limited
            train = Departure((None, None), "", departs, what.number, what.stop)
            status = (await railradar.statuses([train], now)).get(train)
            if status and status.live:
                departs, live = departs + timedelta(minutes=status.delay), True
                gone = status.gone
        notice, shut = "", False
        if what.route:
            metro = Departure((what.route, None), "", departs, stop=what.stop)
            found = [a for a in await alerts.now(now) or [] if a.on_line(metro)]
            found.sort(key=lambda alert: not alert.shuts(metro))
            shut = bool(found) and found[0].shuts(metro)
            notice = render.alert(found[0], now, reminder.language) if found else ""
        gone = gone or now > departs + timedelta(minutes=1)
        ready.append(
            (reminder, render.reminder(reminder, departs, live, status, gone, now, notice, shut))
        )
    return ready
