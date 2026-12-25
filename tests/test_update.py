import asyncio
import os
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import updates
from app.channels import telegram as channel
from app.stops.resolver import Stations
from app.transit.buses import Buses
from app.transit.otp import IST
from pipeline import update

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=IST)
DAYS = "monday,tuesday,wednesday,thursday,friday,saturday,sunday"


def feed(path: Path, name: str, trips=10, ends="20270531", stops=("CSMT", "DR"), without=()):
    """A tiny timetable, with every file that ours have."""
    tables = {
        "stops": ["stop_id,stop_name,stop_lat,stop_lon", *(f"{s},{s},19.0,72.8" for s in stops)],
        "routes": ["route_id,agency_id,route_short_name,route_long_name", f"r,a,{name},Long"],
        "trips": [
            "route_id,service_id,trip_id,trip_headsign",
            *(f"r,all,t{n},{stops[-1]}" for n in range(trips)),
        ],
        "stop_times": [
            "trip_id,departure_time,stop_id,stop_sequence",
            *(f"t{n},12:{n:02}:00,{s},{i}" for n in range(trips) for i, s in enumerate(stops)),
        ],
        "calendar": [f"service_id,{DAYS},start_date,end_date", f"all{',1' * 7},20260101,{ends}"],
        "translations": ["table_name,record_id,language,translation"],
        "frequencies": ["trip_id,start_time,end_time,headway_secs"],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for table, lines in tables.items():
            if table not in without:
                z.writestr(f"{table}.txt", "\n".join(lines))
    return path


@pytest.fixture
def world(monkeypatch, tmp_path):
    """Our data folder, a publisher, and a planner that says yes. Returns what was done."""
    for name in ("RAW", "NEW", "GRAPHS"):
        monkeypatch.setattr(update, name, tmp_path / name.lower())
    monkeypatch.setattr(update, "DATABASE", tmp_path / "buses.sqlite")
    folder = update.RAW / "2026-12-22"
    for name in update.FEEDS:
        feed(folder / name / f"{name}.gtfs.zip", name)
    (folder / "map").mkdir()
    (folder / "map" / "mumbai.osm.pbf").write_text("map")
    graph = update.GRAPHS / "small"
    graph.mkdir(parents=True)
    (graph / "graph.obj").write_text("old")
    os.utime(graph / "graph.obj", (NOW.timestamp(),) * 2)
    config = '{"transitFeeds": [{"feedId": "metro"}, {"feedId": "rail"}]}'
    (graph / "build-config.json").write_text(config)
    monkeypatch.setattr(update, "served", lambda: ("small", True))
    monkeypatch.setattr(update, "interchanges", list)
    monkeypatch.setattr(update, "check_buses", lambda *args: world.checked.append(args[1]))

    class World:
        def __init__(self):
            self.did, self.works, self.new, self.checked = [], True, {}, []
            self.graph = graph

        def publish(self, name, **changes):
            self.new[name] = feed(tmp_path / "site" / f"{name}.zip", name, **changes)

        def run(self, force=False):
            return update.update(force, NOW)

    world = World()

    def catalog():
        latest = {f: folder / f / f"{f}.gtfs.zip" for f in update.FEEDS} | world.new
        return {
            update.FEEDS[f]: {"sha256": update.sha256(p), "download": f} for f, p in latest.items()
        }

    def fetch(name, dest, sha):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(world.new[name].read_bytes())
        return name

    def new_graph(name, feeds, raw, running):
        world.did.append("built")
        built = update.GRAPHS / f"{name}-new"
        built.mkdir()
        (built / "graph.obj").write_text("new")
        (built / "build-config.json").write_text(config)

    monkeypatch.setattr(update, "load_catalog", catalog)
    monkeypatch.setattr(update, "fetch", fetch)
    monkeypatch.setattr(update, "new_graph", new_graph)
    monkeypatch.setattr(update, "docker", lambda *args: world.did.append(args[0]))
    monkeypatch.setattr(update, "start_planner", lambda name: world.did.append("start"))
    monkeypatch.setattr(update, "planner_works", lambda feeds: world.works)
    return world


def folders() -> list[str]:
    return sorted(p.name for p in update.RAW.iterdir())


def test_nothing_new(world):
    assert world.run() == "nothing new"
    assert world.did == [] and folders() == ["2026-12-22"]


def test_a_new_train_timetable(world):
    world.publish("rail", trips=12)
    assert world.run() == "new rail timetable, new planner graph"
    assert world.did == ["built", "stop", "start"]
    assert (world.graph / "graph.obj").read_text() == "new"
    assert folders() == ["2026-12-22", "2026-12-25"]
    # The new folder is complete, since everything reads only the newest one
    newest = update.RAW / "2026-12-25"
    assert update.trips_on(newest / "rail" / "rail.gtfs.zip", NOW.date()) == 12
    assert (newest / "map" / "mumbai.osm.pbf").exists()
    assert Stations(raw=update.RAW).find("CSMT", "train")
    assert update.DATABASE.exists() and not update.NEW.exists()


def test_new_buses_do_not_stop_the_planner(world):
    world.publish("bus", trips=12)
    assert world.run() == "new bus timetable"
    assert world.did == []


def test_the_planner_is_built_again_before_its_days_run_out(world):
    old = (NOW - timedelta(days=update.GRAPH_DAYS + 1)).timestamp()
    os.utime(world.graph / "graph.obj", (old, old))
    assert world.run() == "new planner graph"
    days = 60  # transitServiceEnd in otp/build-config.json
    assert '"P60D"' in Path("otp/build-config.json").read_text()
    assert update.GRAPH_DAYS * 2 < days


@pytest.mark.parametrize(
    "name, changes, why",
    [
        ("rail", {"trips": 5}, "only 5 trips"),
        ("rail", {"ends": "20261227"}, "nothing runs on 2026-12-28"),
        ("rail", {"without": ["translations"]}, "no translations.txt"),
        ("rail", {"stops": ("DR", "TNA", "KYN")}, "stations we use are gone: rail:CSMT"),
        ("metro", {"without": ["stop_times"]}, "no stop_times.txt"),
        ("bus", {"trips": 0}, "only 0 trips"),
    ],
)
def test_bad_data_changes_nothing(world, name, changes, why):
    world.publish(name, **changes)
    with pytest.raises(update.Refused, match=why):
        world.run()
    assert world.did == [] and folders() == ["2026-12-22"]
    assert not update.DATABASE.exists()


def test_a_damaged_download(world):
    world.publish("rail")
    world.new["rail"].write_text("not a zip")
    with pytest.raises(update.Refused, match="can't be read"):
        world.run()


def test_back_to_the_old_graph_if_the_new_one_does_not_work(world):
    world.publish("rail", trips=12)
    world.works = False
    with pytest.raises(update.Refused, match="could not plan"):
        world.run()
    assert (world.graph / "graph.obj").read_text() == "old"
    assert world.did[-1] == "start"  # with the old one
    assert folders() == ["2026-12-22"] and not update.DATABASE.exists()


def test_after_a_crash_in_the_middle_of_the_swap(world):
    world.graph.rename(world.graph.with_name("small-old"))
    assert world.run() == "nothing new"
    assert (world.graph / "graph.obj").read_text() == "old"


def test_a_running_bot_does_not_block_the_new_bus_file(world):
    world.run(force=True)
    buses = Buses(update.DATABASE)
    buses._open()
    world.publish("bus", trips=12)
    world.run()  # Windows can't replace a file that is open
    assert buses._db.execute("SELECT count(*) FROM trips").fetchone() == (10,)
    buses.reload()
    assert buses._open().execute("SELECT count(*) FROM trips").fetchone() == (12,)


def hours_ago(hours: float) -> str:
    return (NOW - timedelta(hours=hours)).isoformat()


@pytest.mark.parametrize(
    "tried, checked, hour, due",
    [
        (None, None, 12, True),  # never
        (26, 26, 12, False),  # wait for the night
        (26, 26, 3, True),
        (5, 5, 3, False),  # already tonight
        (80, 80, 12, True),  # the laptop is never on at night
        (2, 80, 12, False),  # it just failed
        (7, 80, 12, True),
    ],
)
def test_when_to_look(tried, checked, hour, due):
    now = NOW.replace(hour=hour)
    shift = (now - NOW).total_seconds() / 3600
    times = {"tried": tried, "checked": checked}
    status = {key: hours_ago(ago - shift) for key, ago in times.items() if ago is not None}
    assert updates.is_due(status, now) == due


def test_the_team_is_warned_two_weeks_before():
    status = {"ends": {"bus": "2027-02-15", "rail": "2027-05-31"}}
    assert updates.warning(status, datetime(2027, 2, 1).date()) is None
    text = updates.warning(status, datetime(2027, 2, 2).date())
    assert "The bus timetable ends in 13 days (15 February 2027)." in text and "rail" not in text
    assert "No newer one" in text
    text = updates.warning(status | {"error": "ConnectError"}, datetime(2027, 2, 16).date())
    assert "has ended" in text and "ConnectError" in text


def test_one_warning_a_day(monkeypatch, tmp_path):
    monkeypatch.setattr(updates, "STATUS", tmp_path / "update.json")
    monkeypatch.setattr(updates.settings, "auto_update", False)
    monkeypatch.setattr(updates, "LOOK_SECONDS", 0.01)
    updates.write_status({"ends": {"bus": "2020-01-01"}})
    sent = []

    async def warn(text):
        sent.append(text)

    async def run():
        task = asyncio.create_task(updates.keep_updated(warn))
        await asyncio.sleep(0.1)
        task.cancel()

    asyncio.run(run())
    assert len(sent) == 1


def test_the_bot_loads_new_data_between_answers(monkeypatch):
    versions = [1, 1, 2]  # and 2 from then on
    used, loads = [], []

    class Telegram:
        calls = 0

        async def call(self, method, **params):
            self.calls += 1
            if self.calls > 4:
                raise channel.TelegramError("getUpdates", 401, "stop")
            await asyncio.sleep(0.01)  # time for the last answer to finish
            return [{"update_id": self.calls, "message": {}}]

    async def handle(message, telegram, reader, stations, sessions):
        used.append(stations)

    monkeypatch.setattr(channel, "version", lambda: versions.pop(0) if len(versions) > 1 else 2)
    monkeypatch.setattr(channel, "forget_old_data", lambda: loads.append(1))
    monkeypatch.setattr(channel, "Stations", lambda: "new")
    monkeypatch.setattr(channel, "handle", handle)
    with pytest.raises(channel.TelegramError):
        asyncio.run(channel.poll(Telegram(), None, "old"))
    assert used == ["old", "new", "new", "new"] and len(loads) == 1
