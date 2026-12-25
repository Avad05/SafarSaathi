"""Bring the timetables up to date, and swap them in only if they pass every check.

    uv run python -m pipeline.update            # what the bot runs by itself, about once a day
    uv run python -m pipeline.update --force    # build everything again, even if nothing is new

New files are made on the side, in data/new and data/graph/<name>-new, so a bad feed, a lost
connection or a crash leaves the bot with the data it had. The planner is away for about a minute
while it restarts. The map is not updated: run pipeline.download for that.
"""

import argparse
import asyncio
import csv
import io
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

from app.stops.resolver import NICKNAMES, Stations
from app.transit.buses import DATABASE, Buses, NoBusData
from app.transit.otp import IST
from app.updates import write_status
from pipeline import build_buses, build_graph
from pipeline.download import FEEDS, fetch, load_catalog, sha256
from pipeline.interchanges import interchanges

RAW, NEW, GRAPHS = Path("data/raw"), Path("data/new"), Path("data/graph")
LOCK = Path("data/update.lock")
LOCK_HOURS = 2  # an older one was left by a crash
# The planner keeps 60 days of trips from the day it was built (otp/build-config.json)
GRAPH_DAYS = 21
KEPT = 0.8  # a feed that suddenly lost more than a fifth is broken, or cut in half
DAYS_AHEAD = 7
FILES = {"stops", "routes", "trips", "stop_times", "calendar"}
ALSO = {"rail": {"translations"}, "metro": {"translations", "frequencies"}, "bus": set()}
KNOWN_STATIONS = ("CSMT", "Churchgate", "Dadar", "Thane", "Andheri", "Kurla", "Panvel", "Vashi")
BUILD_MB, BUILD_HEAP = 1500, "1100m"
CONTAINER = "safarsaathi-otp-1"


class Refused(Exception):
    """The new data is not good enough, or can't be built. We keep what we have."""


def rows(feed: Path, table: str) -> list[dict]:
    with zipfile.ZipFile(feed) as z:
        return list(csv.DictReader(io.TextIOWrapper(z.open(f"{table}.txt"), "utf-8-sig")))


def trips_on(feed: Path, day: date) -> int:
    """How many trips run on this day."""
    with zipfile.ZipFile(feed) as z:
        changes = "calendar_dates.txt" in z.namelist()
    key = f"{day:%Y%m%d}"
    running = {
        c["service_id"]
        for c in rows(feed, "calendar")
        if c[f"{day:%A}".lower()] == "1" and c["start_date"] <= key <= c["end_date"]
    }
    for change in rows(feed, "calendar_dates") if changes else []:
        if change["date"] == key:
            (running.add if change["exception_type"] == "1" else running.discard)(
                change["service_id"]
            )
    counts = Counter(t["service_id"] for t in rows(feed, "trips"))
    return sum(counts[service] for service in running)


def check_feed(name: str, new: Path, old: Path, today: date) -> None:
    try:
        with zipfile.ZipFile(new) as z:
            missing = {f"{t}.txt" for t in FILES | ALSO[name]} - set(z.namelist())
            if missing:
                raise Refused(f"{name}: no {', '.join(sorted(missing))}")
            if broken := z.testzip():
                raise Refused(f"{name}: {broken} is damaged")
        for table in ("stops", "routes", "trips"):
            now, before = len(rows(new, table)), len(rows(old, table))
            if now < before * KEPT:
                raise Refused(f"{name}: only {now} {table}, and there were {before}")
        for ahead in range(DAYS_AHEAD):
            day = today + timedelta(days=ahead)
            if not trips_on(new, day):
                raise Refused(f"{name}: nothing runs on {day}")
    except (zipfile.BadZipFile, KeyError, ValueError) as error:
        raise Refused(f"{name}: can't be read ({type(error).__name__}: {error})") from error


def check_stations(new: Path, old: Path) -> None:
    """The names and IDs that our own code and lists count on."""
    try:
        after = Stations(raw=new.parent)
    except (KeyError, ValueError) as error:
        raise Refused(f"stations can't be read ({type(error).__name__}: {error})") from error
    before = Stations(raw=old.parent)
    used = {*NICKNAMES, *(row[end] for row in interchanges() for end in ("from", "to"))}
    if gone := sorted((used & before.names.keys()) - after.names.keys()):
        raise Refused(f"stations we use are gone: {', '.join(gone)}")
    for name in KNOWN_STATIONS:
        if before.find(name, "train") and not after.find(name, "train"):
            raise Refused(f"no station is called {name} any more")


def check_buses(database: Path, raw: Path, now: datetime) -> None:
    async def ask() -> int:
        offline = httpx.MockTransport(lambda request: httpx.Response(503))
        buses, stations = Buses(database, offline), Stations(raw=raw.parent)
        noon = (now + timedelta(days=1)).replace(hour=12, minute=0)
        stops = buses.find("Andheri", stations)
        return len(await buses.next(stops, None, None, noon, now)) if stops else 0

    try:
        found = asyncio.run(ask())
    except NoBusData as error:
        raise Refused(f"bus: {error}") from error
    if not found:
        raise Refused("bus: no buses from Andheri tomorrow at noon")


def stage(changed: list[str], catalog: dict, current: Path, now: datetime) -> Path:
    """A new download folder: what changed, and the rest from the last one."""
    name = f"{now:%Y-%m-%d}"
    folder = NEW / (f"{name}-{now:%H%M}" if (RAW / name).exists() else name)
    for feed in FEEDS:
        dest = folder / feed / f"{feed}.gtfs.zip"
        if feed in changed:
            published = catalog[FEEDS[feed]]
            print(fetch(published["download"], dest, published["sha256"]), flush=True)
        else:
            dest.parent.mkdir(parents=True)
            shutil.copy(current / feed / dest.name, dest)
    (folder / "map").mkdir()
    for source in (current / "map").glob("*.pbf"):
        os.link(source, folder / "map" / source.name)  # takes no extra room on the disk
    return folder


def docker(*args: str) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True, check=False)
    if done.returncode:
        raise Refused(f"docker {args[0]}: {(done.stderr.strip() or 'failed').splitlines()[-1]}")
    return done.stdout.strip()


def served() -> tuple[str, bool]:
    """The graph the planner uses, and whether it is running now."""
    try:
        shape = "{{range .Mounts}}{{.Source}}{{end}}|{{.State.Running}}"
        source, _, running = docker("inspect", CONTAINER, "--format", shape).partition("|")
        return source.replace("\\", "/").rstrip("/").split("/")[-1], running == "true"
    except (Refused, FileNotFoundError):
        return os.environ.get("OTP_GRAPH", "small"), False


def free_mb() -> float:
    total = int(docker("info", "--format", "{{.MemTotal}}")) / 1e6
    units = {"KiB": 1 / 1024, "MiB": 1, "GiB": 1024, "B": 0, "kB": 0}
    used = 0.0
    for line in docker("stats", "--no-stream", "--format", "{{.MemUsage}}").splitlines():
        amount = line.split("/")[0].strip()
        unit = next(u for u in units if amount.endswith(u))
        used += float(amount.removesuffix(unit)) * units[unit]
    return total - used


def start_planner(name: str) -> None:
    done = subprocess.run(
        ["docker", "compose", "--profile", "otp", "up", "-d", "--force-recreate", "otp"],
        env=os.environ | {"OTP_GRAPH": name},
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode:
        raise Refused(f"the planner did not start: {done.stderr.strip()[-200:]}")


def planner_works(feeds: list[str]) -> bool:
    """Plans known trips with the new graph, once it has loaded."""
    options = [] if "bus" in feeds else ["--no-bus"]
    for _ in range(12):
        time.sleep(10)
        if not served()[1]:  # it could not read the graph
            return False
        done = subprocess.run(
            [sys.executable, "-m", "pipeline.check_graph", *options],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if done.returncode == 0:
            return True
        # No answer yet means that it is still loading
        if "ConnectError" not in done.stderr and "RemoteProtocolError" not in done.stderr:
            print(done.stdout[-600:], done.stderr[-600:], flush=True)
            if "ReadError" not in done.stderr:
                return False
    return False


def move(source: Path, dest: Path) -> None:
    """Docker or a virus scanner may hold a folder for a moment."""
    for _ in range(10):
        try:
            source.rename(dest)
            return
        except PermissionError:
            time.sleep(2)
    source.rename(dest)


def new_graph(name: str, feeds: list[str], raw: Path, running: bool) -> Path:
    built = GRAPHS / f"{name}-new"
    shutil.rmtree(built, ignore_errors=True)
    if free_mb() < BUILD_MB + 200:
        if not running:
            raise Refused("Docker has too little free memory to build the planner's graph")
        print("Little memory, so the planner stops while its new graph is built", flush=True)
        docker("stop", CONTAINER)
    limits = {"heap": BUILD_HEAP, "limit": f"{BUILD_MB}m", "cpus": "2"}
    try:
        build_graph.build(built, feeds, raw, **limits)
    except (subprocess.CalledProcessError, OSError, ValueError) as error:
        shutil.rmtree(built, ignore_errors=True)
        if running:
            docker("start", CONTAINER)
        raise Refused(f"the planner's graph could not be built ({error})") from error
    return built


def swap_graph(name: str, feeds: list[str], running: bool) -> None:
    """Start the planner with the new graph. If it can't plan our trips, go back to the old one."""
    graph, new, old = (GRAPHS / f"{name}{end}" for end in ("", "-new", "-old"))
    if served()[1]:
        docker("stop", CONTAINER)
    shutil.rmtree(old, ignore_errors=True)
    if graph.exists():
        move(graph, old)
    move(new, graph)
    works = False
    try:
        start_planner(name)
        works = planner_works(feeds)
    finally:
        if not works and old.exists():
            docker("stop", CONTAINER)
            shutil.rmtree(graph)
            move(old, graph)
            if running:
                start_planner(name)
    if not works:
        raise Refused("the planner could not plan our test trips with the new data")
    if not running:
        docker("stop", CONTAINER)


def recover(name: str) -> None:
    """Finish what an update that was cut off in the middle of a swap left behind."""
    graph, old = GRAPHS / name, GRAPHS / f"{name}-old"
    if not graph.exists() and old.exists():
        move(old, graph)
    shutil.rmtree(NEW, ignore_errors=True)


def update(force: bool, now: datetime) -> str:
    current = max(p for p in RAW.iterdir() if p.is_dir())
    name, running = served()
    recover(name)
    catalog = load_catalog()
    ours = {feed: current / feed / f"{feed}.gtfs.zip" for feed in FEEDS}
    changed = [f for f, path in ours.items() if sha256(path) != catalog[FEEDS[f]]["sha256"]]
    graph = GRAPHS / name
    feeds, age = ["metro", "rail"], None
    if (graph / "graph.obj").exists():
        config = json.loads((graph / "build-config.json").read_text())
        feeds = [feed["feedId"] for feed in config["transitFeeds"]]
        age = now - datetime.fromtimestamp((graph / "graph.obj").stat().st_mtime, IST)
    old_graph = age is None or age > timedelta(days=GRAPH_DAYS)
    if not (changed or old_graph or force):
        return "nothing new"

    raw = stage(changed, catalog, current, now) if changed else current
    for feed in changed:
        check_feed(feed, raw / feed / f"{feed}.gtfs.zip", ours[feed], now.date())
    if changed:
        check_stations(raw, current)
    buses = None
    if changed or force:
        buses = NEW / "buses.sqlite"
        build_buses.build(raw, buses)
        check_buses(buses, raw, now)
    # Last, because it is the only part that people can notice
    rebuild = old_graph or force or bool(set(changed) & set(feeds))
    if rebuild:
        new_graph(name, feeds, raw, running)
        swap_graph(name, feeds, running)
    if buses:
        for _ in range(10):
            try:
                buses.replace(DATABASE)
                break
            except PermissionError:  # the bot is reading it right now
                time.sleep(1)
        else:
            raise Refused(f"{DATABASE} is in use. Restart the bot, then run this again")
    # Last: until this is done, the next update sees the same feeds as new and tries again
    if changed:
        move(raw, RAW / raw.name)
    shutil.rmtree(NEW, ignore_errors=True)
    return ", ".join(
        [f"new {feed} timetable" for feed in changed]
        + (["new planner graph"] if rebuild else [])
        + (["new bus file"] if buses and not changed else [])
    )


def ends(now: datetime) -> dict[str, str]:
    """The last day of each timetable we use."""
    current = max(p for p in RAW.iterdir() if p.is_dir())
    last = {
        f: max(c["end_date"] for c in rows(current / f / f"{f}.gtfs.zip", "calendar"))
        for f in FEEDS
    }
    return {f: f"{datetime.strptime(day, '%Y%m%d').date()}" for f, day in last.items()}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    if LOCK.exists() and time.time() - LOCK.stat().st_mtime > LOCK_HOURS * 3600:
        LOCK.unlink()
    try:
        LOCK.touch(exist_ok=False)
    except FileExistsError:
        sys.exit(f"Another update is running. If not, delete {LOCK}")
    now = datetime.now(IST)
    status = {"tried": now.isoformat(timespec="seconds")}
    try:
        result = update(args.force, now)
        status |= {"checked": status["tried"], "error": None, "ends": ends(now)}
        if result != "nothing new":
            status |= {"updated": status["tried"], "result": result}
        print(f"Done: {result}. Timetables end on {status['ends']}")
    except (Refused, httpx.HTTPError, OSError, KeyError, ValueError) as error:
        status["error"] = f"{type(error).__name__}: {error}"[:300]
        sys.exit(f"Kept the old data. {status['error']}")
    finally:
        write_status(status)
        LOCK.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
