"""Keep the bot's data fresh: run pipeline.update by itself, load what it brings, and warn the
team when a timetable is about to end."""

import asyncio
import json
import logging
import os
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from app.config import settings
from app.transit.buses import DATABASE, buses
from app.transit.fares import fares
from app.transit.metro import metro

log = logging.getLogger(__name__)

RAW, STATUS, LOG = Path("data/raw"), Path("data/update.json"), Path("data/update.log")
LOOK_SECONDS = 600
NIGHT = range(1, 5)  # hours when hardly anyone travels, as the planner has to restart
EVERY = timedelta(hours=20)
# Laptops are off at night, so after this long any time will do
OVERDUE = timedelta(days=3)
WARN_DAYS = 14


def read_status() -> dict:
    try:
        return json.loads(STATUS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_status(changes: dict) -> None:
    part = STATUS.with_suffix(".part")
    part.write_text(json.dumps(read_status() | changes, indent=2), encoding="utf-8")
    part.replace(STATUS)


def is_due(status: dict, now: datetime) -> bool:
    """At night, or at any time if the last one that worked was days ago."""

    def since(key: str) -> timedelta:
        return now - datetime.fromisoformat(status[key]) if status.get(key) else timedelta.max

    if since("tried") < (EVERY if since("checked") < OVERDUE else timedelta(hours=6)):
        return False
    return now.hour in NIGHT or since("checked") >= OVERDUE


def warning(status: dict, today: date) -> str | None:
    """For the team, not for commuters."""
    ending = {
        feed: (date.fromisoformat(day) - today).days for feed, day in status.get("ends", {}).items()
    }
    soon = {feed: left for feed, left in ending.items() if left < WARN_DAYS}
    if not soon:
        return None
    lines = [
        f"The {feed} timetable {f'ends in {left} days' if left >= 0 else 'has ended'}"
        f" ({date.fromisoformat(status['ends'][feed]):%d %B %Y})."
        for feed, left in soon.items()
    ]
    why = f"The last update failed: {status['error']}" if status.get("error") else (
        "No newer one has been published yet."
    )  # fmt: skip
    return "\n".join(["⚠️ For the SafarSaathi team", *lines, why])


def version() -> tuple:
    """Changes when there is new data to load."""
    folders = [p.name for p in RAW.iterdir() if p.is_dir()] if RAW.exists() else []
    made = DATABASE.stat().st_mtime_ns if DATABASE.exists() else 0
    return max(folders, default=""), made


def forget_old_data() -> None:
    buses.reload()
    metro.reload()
    fares.reload()


async def run_update() -> None:
    """In a program of its own, which goes on if the bot is stopped."""
    log.info("Looking for new timetables. Details are in %s", LOG)
    apart = {"start_new_session": True}
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.BELOW_NORMAL_PRIORITY_CLASS
        apart = {"creationflags": flags}
    with LOG.open("w", encoding="utf-8") as out:  # noqa: ASYNC230
        work = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "pipeline.update",
            stdout=out, stderr=out, env=os.environ | {"PYTHONUTF8": "1"}, **apart,
        )  # fmt: skip
        await work.wait()
    lines = LOG.read_text(encoding="utf-8").splitlines()
    log.log(logging.WARNING if work.returncode else logging.INFO, "%s", lines[-1] if lines else "")


async def keep_updated(warn) -> None:
    """`warn` sends a message to the team. At most one a day."""
    while True:
        try:
            now = datetime.now().astimezone()
            if settings.auto_update and is_due(read_status(), now):
                await run_update()
            status = read_status()
            text = warning(status, now.date())
            if text and status.get("warned") != f"{now.date()}":
                log.warning("%s", text)
                await warn(text)
                write_status({"warned": f"{now.date()}"})
        except Exception as error:  # noqa: BLE001, the bot must go on without updates
            log.error("Could not update the timetables: %s", type(error).__name__)
        await asyncio.sleep(LOOK_SECONDS)
