"""Build data/buses.sqlite from the newest bus timetable, for next-bus answers.

    uv run python -m pipeline.build_buses

The bot reads this file itself, so buses don't need the big route planner graph. Run it again
after every download.
"""

import csv
import io
import math
import sqlite3
import time
import zipfile
from array import array
from collections import defaultdict
from pathlib import Path

from app.transit.buses import DATABASE

NEAR_STATION_KM = 0.5

TABLES = """
CREATE TABLE meta (valid_until TEXT);
CREATE TABLE stops (id TEXT PRIMARY KEY, name TEXT, lat REAL, lon REAL);
CREATE TABLE near (station TEXT, stop TEXT, km REAL);
CREATE TABLE patterns (id INTEGER PRIMARY KEY, route TEXT, towards TEXT);
CREATE TABLE calls (stop TEXT, pattern INTEGER, seq INTEGER, km REAL);
CREATE TABLE trips (id TEXT, pattern INTEGER, times BLOB);
"""
INDEXES = """
CREATE INDEX calls_stop ON calls (stop);
CREATE INDEX trips_pattern ON trips (pattern);
CREATE INDEX near_station ON near (station);
"""


def rows(feed: Path, name: str):
    with zipfile.ZipFile(feed) as z, z.open(name) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, "utf-8-sig"))


def seconds(clock: str) -> int:
    hours, minutes, secs = clock.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + int(secs)


def km(a: tuple[float, float], b: tuple[float, float]) -> float:
    x = math.radians(b[1] - a[1]) * math.cos(math.radians(a[0]))
    return 6371 * math.hypot(x, math.radians(b[0] - a[0]))


def position(stop: dict) -> tuple[float, float]:
    return float(stop["stop_lat"]), float(stop["stop_lon"])


def build(raw: Path, database: Path) -> None:
    feeds = {f: raw / f / f"{f}.gtfs.zip" for f in ("bus", "rail", "metro")}
    stops = {s["stop_id"]: s for s in rows(feeds["bus"], "stops.txt")}
    at = {stop_id: position(s) for stop_id, s in stops.items()}
    routes = {r["route_id"]: r["route_short_name"] for r in rows(feeds["bus"], "routes.txt")}
    trips = {t["trip_id"]: t for t in rows(feeds["bus"], "trips.txt")}
    calls = defaultdict(list)
    for r in rows(feeds["bus"], "stop_times.txt"):
        calls[r["trip_id"]].append(
            (int(r["stop_sequence"]), r["stop_id"], seconds(r["departure_time"]))
        )

    database.parent.mkdir(parents=True, exist_ok=True)
    part = database.with_suffix(".part")
    part.unlink(missing_ok=True)
    db = sqlite3.connect(part)
    db.executescript(TABLES)
    db.execute(
        "INSERT INTO meta SELECT ?",
        [max(c["end_date"] for c in rows(feeds["bus"], "calendar.txt"))],
    )
    db.executemany(
        "INSERT INTO stops VALUES (?, ?, ?, ?)",
        [(i, s["stop_name"].strip(), *at[i]) for i, s in stops.items()],
    )
    for feed in ("rail", "metro"):
        for station in rows(feeds[feed], "stops.txt"):
            here = position(station)
            near = [(stop, km(here, there)) for stop, there in at.items()]
            near = [(stop, away) for stop, away in near if away <= NEAR_STATION_KM]
            db.executemany(
                "INSERT INTO near VALUES (?, ?, ?)",
                [(f"{feed}:{station['stop_id']}", *stop) for stop in near],
            )

    patterns: dict[tuple, int] = {}
    for trip_id, visited in calls.items():
        visited.sort()
        trip = trips[trip_id]
        order = tuple(stop for _, stop, _ in visited)
        key = (trip["route_id"], trip["trip_headsign"], order)
        if key not in patterns:
            patterns[key] = number = len(patterns)
            towards = trip["trip_headsign"] or stops[order[-1]]["stop_name"]
            db.execute(
                "INSERT INTO patterns VALUES (?, ?, ?)", (number, routes[trip["route_id"]], towards)
            )
            travelled = 0.0
            for seq, stop in enumerate(order):
                travelled += km(at[order[seq - 1]], at[stop]) if seq else 0
                db.execute("INSERT INTO calls VALUES (?, ?, ?, ?)", (stop, number, seq, travelled))
        times = array("i", [when for _, _, when in visited]).tobytes()
        db.execute("INSERT INTO trips VALUES (?, ?, ?)", (trip_id, patterns[key], times))
    db.executescript(INDEXES)
    db.commit()
    db.close()
    part.replace(database)


def main() -> None:
    raw = max(p for p in Path("data/raw").iterdir() if p.is_dir())
    started = time.monotonic()
    build(raw, DATABASE)
    size = DATABASE.stat().st_size / 1e6
    print(
        f"{DATABASE}: {size:.0f} MB from the {raw.name} download, {time.monotonic() - started:.0f} s"
    )


if __name__ == "__main__":
    main()
