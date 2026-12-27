"""Remember each chat's last question for a few minutes, so "and after that?" makes sense.

Kept in memory only, never written to disk or logged. Restarting the bot forgets everything.
"""

import asyncio
import time
from dataclasses import dataclass, field, fields
from datetime import datetime, timedelta
from typing import Literal

from app.stops.landmarks import Spot
from app.stops.text import normalise
from app.transit.alerts import Alert
from app.transit.day import Way
from app.understanding.schema import Query, Visit, When

KEEP_SECONDS = 600
PIN_LASTS = timedelta(minutes=10)
Button = Literal["later", "back", "bus", "train", "auto", "services", "remind", "day"]


@dataclass
class Session:
    question: Query | None = None  # the last trip question, with its follow-ups filled in
    time_given: datetime | None = None  # the time in it is the first one after this
    missing: Literal["origin", "destination", "stops"] | None = None  # what we asked them for
    plan: Query | None = None  # the last day out they planned
    looking: Query | None = None  # the last time they asked what there is to see
    way: Way | None = None  # the trip we suggested last
    legs: list[tuple[str, str]] = field(default_factory=list)  # label, and one part of the day
    live: list[tuple[str, str]] = field(default_factory=list)  # label, and a bus to follow
    shown_until: datetime | None = None  # when the last train we showed leaves
    arrives: datetime | None = None  # when the first trip we showed gets there
    not_before: datetime | None = None  # for the way back: they must get there first
    buttons: list[Button] = field(default_factory=list)  # that make sense after the last reply
    places: list[tuple[str, str]] = field(default_factory=list)  # label, and what to show on a map
    tickets: list[str] = field(default_factory=list)  # what the last trip needs, see fares.py
    chat: int | None = None  # who to send a reminder to
    trains: list[tuple] = field(default_factory=list)  # what we showed, and when to set off for it
    unset: list[tuple[str, str]] = field(default_factory=list)  # label, and reminder to cancel
    notices: list[Alert] = field(default_factory=list)  # closures and delays on this trip
    by_rail: bool = False  # they pressed "by train"
    by_auto: bool = False  # or "with an auto"
    best_only: bool = False  # for a part of a day out: no later trains, so it takes less time
    from_door: bool = False  # `shown_until` is when they set off, not when a train leaves
    pin: Spot | None = None  # the location they shared, forgotten with the rest
    pin_time: datetime | None = None
    reply_id: str | None = None  # so a button on an older reply is not taken for this one
    used: float = 0.0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)  # one message at a time

    def clear(self) -> None:
        """Forget what they told us. A message that is waiting for the lock still holds this."""
        new = Session(chat=self.chat, used=self.used, lock=self.lock)
        for one in fields(self):
            setattr(self, one.name, getattr(new, one.name))

    def context(self) -> str | None:
        """What Gemini needs to know to understand a follow-up."""
        if not self.question:
            return None
        fields = {"language", "intent", "origin", "destination", "via", "mode", "time"}
        fields |= {"stops"} if self.question.stops else set()
        text = f"Previous question: {self.question.model_dump_json(include=fields)}"
        if self.missing:
            text += f"\nThe bot then asked for the {self.missing}."
        return text

    def add_day(self, new: Query, now: datetime) -> Query:
        """A day out, or a change to the one they planned before."""
        old, missing = self.plan, self.missing
        if old and new.follow_up:
            changes = {
                "origin": new.origin or old.origin,
                "destination": new.destination or old.destination,
                "time": new.time if _says_when(new) else old.time,
                "stops": _changed(old.stops, new.stops),
                "in_order": new.in_order or old.in_order,
                "intent": "itinerary",
            }
            if missing == "origin" and not new.origin and new.destination:
                changes |= {"origin": new.destination, "destination": old.destination}
            new = new.model_copy(update=changes)
        self.start(new, now)
        self.plan = new
        return new

    def look(self, new: Query, now: datetime) -> Query:
        """What there is to see, or a change to the last time they asked: "and temples?" """
        old, place = self.looking, new.origin or new.destination
        if old and new.follow_up:
            place = place or old.origin
            changes = {
                "intent": "sights",
                "time": new.time if _says_when(new) else old.time,
                "interest": new.interest or old.interest,
                "minutes_free": new.minutes_free or old.minutes_free,
            }
            new = new.model_copy(update=changes)
        new = new.model_copy(update={"origin": place, "destination": None})
        self.start(new, now)
        self.looking = new
        return new

    def add(self, new: Query, now: datetime) -> Query:
        """Fill in what a follow-up leaves out. Anything else starts a new question."""
        old = self.question
        if old and _continues(new, old):
            changes = {
                "origin": new.origin or old.origin,
                "destination": new.destination or old.destination,
                "mode": old.mode if new.mode == "any" else new.mode,
            }
            same_trip = _is_way_back(new, old) or all(
                getattr(new, end) in (None, getattr(old, end)) for end in ("origin", "destination")
            )
            changes["via"] = new.via or (old.via if same_trip or self.missing else None)
            if new.mode in ("any", "bus") and (self.missing or not (new.origin or new.destination)):
                changes["route"] = new.route or old.route
            if new.time.type == "later" or self.missing:
                changes["intent"] = old.intent
            if not _says_when(new):
                changes["time"] = old.time
                if _is_way_back(new, old) and self.arrives:
                    changes["time"] = When(type="now", value=None)
                    self.not_before = self.arrives
            elif new.time.day:
                self.time_given, self.not_before = now, None
            else:
                # "At 8 pm?" means the day we were talking about, which may be tomorrow
                day = (self.arrives if _is_way_back(new, old) else self.not_before) or (
                    self.time_given
                )
                self.time_given = max(now, day.replace(hour=0, minute=0))
                self.not_before = None
                if old.time.day and not _is_way_back(new, old):
                    changes["time"] = new.time.model_copy(update={"day": old.time.day})
            self.question = new.model_copy(update=changes)
        else:
            self.start(new, now)
        self.missing = None
        return self.question

    def start(self, new: Query, now: datetime) -> Query:
        """A question that has nothing to do with the last one."""
        self.question = new
        self.time_given = now
        self.missing = self.shown_until = self.arrives = self.not_before = None
        return new

    def ask_where(self, language: str, now: datetime) -> None:
        """They pressed /location. If we had asked where they start from, this is the answer."""
        if self.missing == "origin":
            return
        nowhere = dict.fromkeys(("heard", "origin", "destination", "via", "route"))
        time = When(type="now", value=None)
        near = {"language": language, "intent": "nearest_stop", "mode": "any", "follow_up": False}
        self.start(Query(**nowhere, **near, time=time), now)
        self.ask_for("origin")

    def share(self, pin: Spot, now: datetime) -> None:
        self.pin, self.pin_time = pin, now

    def is_near_pin(self, now: datetime) -> bool:
        """Whether they are likely still where they shared their location."""
        return self.pin is not None and now - self.pin_time < PIN_LASTS

    def press(self, button: Button) -> Query:
        """The follow-up a button stands for, as if they had asked it."""
        old = self.question
        self.by_rail = button == "train"  # even if a bus is quicker
        self.by_auto = button == "auto"
        if button == "train" or (button == "auto" and old.mode == "bus"):
            # "any" in a follow-up keeps the last vehicle, so the bus has to go first
            self.question = old = old.model_copy(update={"mode": "any", "route": None})
        back = button == "back"
        intent = {"remind": "set_reminder", "day": "itinerary"}.get(button, old.intent)
        if button == "services":
            nearby = {"intent": "nearest_stop", "service": "all", "destination": None}
            return old.model_copy(update={**nearby, "heard": None, "follow_up": True})
        return Query(
            heard=None,
            language=old.language,
            intent=intent,
            origin=old.destination if back else None,
            destination=old.origin if back else None,
            via=None,
            mode="bus" if button == "bus" else "any",
            route=None,
            time=When(type="later" if button == "later" else "now", value=None),
            follow_up=True,
        )

    def ask_for(self, missing: Literal["origin", "destination", "stops"]) -> None:
        self.question = self.question.model_copy(
            update={missing: [] if missing == "stops" else None}
        )
        self.missing = missing
        if self.question.intent == "itinerary":
            self.plan = self.question


def _says_when(new: Query) -> bool:
    """ "At 8 pm" or "on Sunday", and not "after that"."""
    return new.time.type not in ("now", "later") or bool(new.time.day)


def _changed(old: list[Visit], new: list[Visit]) -> list[Visit]:
    """The places with what they changed: how long they stay, one more, or one less."""
    changes = {normalise(visit.place): visit for visit in new}
    kept = [changes.pop(normalise(visit.place), visit) for visit in old]
    return [visit for visit in [*kept, *changes.values()] if visit.minutes != 0]


def _is_way_back(new: Query, old: Query) -> bool:
    return bool(new.origin) and (new.origin, new.destination) == (old.destination, old.origin)


def _continues(new: Query, old: Query) -> bool:
    if new.origin and new.destination:
        # A whole trip is a new question, unless it is the way back, or Gemini repeated the place
        # that stays the same
        kept = new.origin == old.origin or new.destination == old.destination
        return new.follow_up and (kept or _is_way_back(new, old))
    return new.follow_up or not (new.origin or new.destination)


class Sessions:
    def __init__(self):
        self._sessions: dict[int, Session] = {}

    def get(self, chat: int) -> Session:
        self.tidy()
        session = self._sessions.setdefault(chat, Session())
        session.used, session.chat = time.monotonic(), chat
        return session

    def tidy(self) -> None:
        """Called often, so that nothing stays longer than we say in the privacy notice."""
        now = time.monotonic()
        self._sessions = {c: s for c, s in self._sessions.items() if now - s.used < KEEP_SECONDS}

    def forget(self, chat: int) -> None:
        self._sessions.pop(chat, None)
