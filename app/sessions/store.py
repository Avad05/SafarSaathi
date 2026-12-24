"""Remember each chat's last question for a few minutes, so "and after that?" makes sense.

Kept in memory only, never written to disk or logged. Restarting the bot forgets everything.
"""

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from app.understanding.schema import Query, When

KEEP_SECONDS = 600
Button = Literal["later", "back", "bus", "train"]


@dataclass
class Session:
    question: Query | None = None  # the last trip question, with its follow-ups filled in
    time_given: datetime | None = None  # the time in it is the first one after this
    missing: Literal["origin", "destination"] | None = None  # what we asked them for
    shown_until: datetime | None = None  # when the last train we showed leaves
    arrives: datetime | None = None  # when the first trip we showed gets there
    not_before: datetime | None = None  # for the way back: they must get there first
    buttons: list[Button] = field(default_factory=list)  # that make sense after the last reply
    reply_id: str | None = None  # so a button on an older reply is not taken for this one
    used: float = 0.0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)  # one message at a time

    def context(self) -> str | None:
        """What Gemini needs to know to understand a follow-up."""
        if not self.question:
            return None
        fields = {"language", "intent", "origin", "destination", "mode", "time"}
        text = f"Previous question: {self.question.model_dump_json(include=fields)}"
        if self.missing:
            text += f"\nThe bot then asked for the {self.missing}."
        return text

    def add(self, new: Query, now: datetime) -> Query:
        """Fill in what a follow-up leaves out. Anything else starts a new question."""
        old = self.question
        if old and _continues(new, old):
            changes = {
                "origin": new.origin or old.origin,
                "destination": new.destination or old.destination,
                "mode": old.mode if new.mode == "any" else new.mode,
            }
            if new.mode in ("any", "bus") and (self.missing or not (new.origin or new.destination)):
                changes["route"] = new.route or old.route
            if new.time.type == "later" or self.missing:
                changes["intent"] = old.intent
            if new.time.type in ("now", "later"):
                changes["time"] = old.time
                if _is_way_back(new, old) and self.arrives:
                    changes["time"] = When(type="now", value=None)
                    self.not_before = self.arrives
            else:
                # "At 8 pm?" means the day we were talking about, which may be tomorrow
                day = (self.arrives if _is_way_back(new, old) else self.not_before) or (
                    self.time_given
                )
                self.time_given = max(now, day.replace(hour=0, minute=0))
                self.not_before = None
            self.question = new.model_copy(update=changes)
        else:
            self.question = new
            self.time_given = now
            self.shown_until = self.arrives = self.not_before = None
        self.missing = None
        return self.question

    def press(self, button: Button) -> Query:
        """The follow-up a button stands for, as if they had asked it."""
        old = self.question
        if button == "train":
            # "any" in a follow-up keeps the last vehicle, so the bus has to go first
            self.question = old = old.model_copy(update={"mode": "any", "route": None})
        back = button == "back"
        return Query(
            heard=None,
            language=old.language,
            intent=old.intent,
            origin=old.destination if back else None,
            destination=old.origin if back else None,
            mode="bus" if button == "bus" else "any",
            route=None,
            time=When(type="later" if button == "later" else "now", value=None),
            follow_up=True,
        )

    def ask_for(self, missing: Literal["origin", "destination"]) -> None:
        self.question = self.question.model_copy(update={missing: None})
        self.missing = missing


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
        now = time.monotonic()
        self._sessions = {c: s for c, s in self._sessions.items() if now - s.used < KEEP_SECONDS}
        session = self._sessions.setdefault(chat, Session())
        session.used = now
        return session

    def forget(self, chat: int) -> None:
        self._sessions.pop(chat, None)
