"""Reminders waiting to be sent, in data/reminders.sqlite.

This is the only thing we write to disk about anyone. Who it is for and which train it is are encrypted, and
the row is deleted once the reminder is sent or cancelled. The key comes from the bot's token in
.env, so the file alone tells nobody anything. A new token makes old reminders unreadable.
"""

import base64
import hashlib
import json
import logging
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from secrets import token_hex

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings
from app.transit.otp import IST

log = logging.getLogger(__name__)

DATABASE = Path("data/reminders.sqlite")
MOST = 10  # for one chat


@dataclass(frozen=True)
class Leaving:
    """The train, metro or bus it is about, in the words of their language."""

    kind: str  # train, metro or bus
    line: str
    towards: str
    place: str  # where it leaves from
    departs: datetime
    set_off: datetime  # earlier than `departs` if they have to get there first
    number: str | None = None  # train number, stop ID and trip ID, to look for delays
    stop: str = ""
    trip: str = ""
    route: str = ""  # short name of the metro line, to look for closures


@dataclass(frozen=True)
class Reminder:
    chat: int
    language: str
    at: datetime
    before: int  # minutes
    what: Leaving
    id: str = ""


class Reminders:
    def __init__(self, path: Path = DATABASE, secret: str | None = None):
        self._path = path
        self._secret = secret
        self._open: tuple[sqlite3.Connection, Fernet] | None = None

    def _db(self) -> tuple[sqlite3.Connection, Fernet]:
        if not self._open:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self._path)
            db.execute("PRAGMA secure_delete = ON")  # overwrite what we delete
            db.execute(
                "CREATE TABLE IF NOT EXISTS reminders (id TEXT PRIMARY KEY, at INTEGER, locked BLOB)"
            )
            secret = settings.telegram_token if self._secret is None else self._secret
            key = hashlib.sha256(b"SafarSaathi reminders:" + secret.encode()).digest()
            self._open = db, Fernet(base64.urlsafe_b64encode(key))
        return self._open

    def add(self, reminder: Reminder) -> str:
        """Save it, instead of any other they have for the same departure."""
        for old in self.of(reminder.chat):
            if (old.what.departs, old.what.line) == (reminder.what.departs, reminder.what.line):
                self.remove(old.id)
        db, box = self._db()
        reminder_id = token_hex(6)
        locked = box.encrypt(json.dumps(asdict(reminder), default=datetime.isoformat).encode())
        with db:
            db.execute(
                "INSERT INTO reminders VALUES (?, ?, ?)",
                (reminder_id, int(reminder.at.timestamp()), locked),
            )
        return reminder_id

    def until(self, when: datetime) -> list[Reminder]:
        """Those to be sent by then, soonest first."""
        db, _ = self._db()
        return self._read(
            db.execute(
                "SELECT id, locked FROM reminders WHERE at <= ? ORDER BY at",
                (int(when.timestamp()),),
            )
        )

    def of(self, chat: int) -> list[Reminder]:
        db, _ = self._db()
        rows = db.execute("SELECT id, locked FROM reminders ORDER BY at")
        return [reminder for reminder in self._read(rows) if reminder.chat == chat]

    def remove(self, reminder_id: str) -> None:
        db, _ = self._db()
        with db:
            db.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))

    def forget(self, chat: int) -> None:
        """All of theirs."""
        for reminder in self.of(chat):
            self.remove(reminder.id)

    def _read(self, rows) -> list[Reminder]:
        _, box = self._db()
        found = []
        for reminder_id, locked in rows.fetchall():
            try:
                saved = json.loads(box.decrypt(locked))
            except InvalidToken:
                log.warning("Deleted a reminder saved with another bot token")
                self.remove(reminder_id)
                continue
            what = saved.pop("what")
            for name in ("departs", "set_off"):
                what[name] = datetime.fromisoformat(what[name]).astimezone(IST)
            saved["at"] = datetime.fromisoformat(saved["at"]).astimezone(IST)
            found.append(Reminder(**saved | {"what": Leaving(**what), "id": reminder_id}))
        return found


reminders = Reminders()
