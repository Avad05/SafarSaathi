"""Check a running OpenTripPlanner: plan known journeys, time them, and compare live bus times.

    uv run python -m pipeline.check_graph           # full graph
    uv run python -m pipeline.check_graph --no-bus  # small graph without buses

Exits with an error if a journey has no public transport route, or if the live feed has buses that
OTP doesn't show as live.
"""

import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from google.transit import gtfs_realtime_pb2

from app.config import settings

IST = timezone(timedelta(hours=5, minutes=30))

# Name -> latitude and longitude, or a stop ID. Dadar needs the ID: its two stations are next to each
# other, and a point between them can snap to a path that is a 25-minute walk from the platform.
PLACES = {
    "Andheri": (19.1197, 72.8464),
    "Borivali": (19.2290, 72.8573),
    "CSMT": "rail:CSMT",
    "Churchgate": (18.9353, 72.8272),
    "Dadar": "rail:DR",
    "Ghatkopar": (19.0860, 72.9081),
    "Kurla": (19.0654, 72.8794),
    "Panvel": (18.9894, 73.1175),
    "Thane": (19.1860, 72.9756),
    "Vashi": (19.0633, 72.9988),
    "Versova": (19.1300, 72.8213),
}
JOURNEYS = [
    ("Andheri", "Churchgate"),
    ("Ghatkopar", "Versova"),
    ("Dadar", "Thane"),
    ("Borivali", "Vashi"),
    ("Kurla", "Panvel"),
    ("Dadar", "CSMT"),
]

PLAN = """
query ($from: PlanLabeledLocationInput!, $to: PlanLabeledLocationInput!, $at: OffsetDateTime!) {
  planConnection(origin: $from, destination: $to, dateTime: {earliestDeparture: $at}, first: 3) {
    edges { node {
      duration
      numberOfTransfers
      legs { mode duration from { name } to { name } route { shortName longName } }
    } }
  }
}
"""

ARRIVALS = """
query ($stops: [String]) {
  stops(ids: $stops) {
    gtfsId
    name
    stoptimesWithoutPatterns(numberOfDepartures: 30, timeRange: 1800) {
      serviceDay scheduledArrival realtimeArrival realtime
      trip { gtfsId route { shortName } }
    }
  }
}
"""


def query(client: httpx.Client, text: str, **variables) -> tuple[dict, float]:
    started = time.monotonic()
    response = client.post(settings.otp_url, json={"query": text, "variables": variables})
    seconds = time.monotonic() - started
    body = response.raise_for_status().json()
    if body.get("errors"):
        sys.exit(f"OTP rejected the query: {body['errors'][0]['message']}")
    return body["data"], seconds


def location(name: str) -> dict:
    place = PLACES[name]
    if isinstance(place, str):
        return {"location": {"stopLocation": {"stopLocationId": place}}}
    latitude, longitude = place
    return {"location": {"coordinate": {"latitude": latitude, "longitude": longitude}}}


def describe(leg: dict) -> str:
    minutes = round(leg["duration"] / 60)
    if leg["mode"] == "WALK":
        return f"walk {minutes}"
    route = leg["route"]["shortName"] or leg["route"]["longName"]
    return f"{leg['mode'].lower()} {route} {leg['from']['name']} > {leg['to']['name']} {minutes}"


def check_journeys(client: httpx.Client) -> bool:
    tomorrow = datetime.now(IST) + timedelta(days=1)
    at = tomorrow.replace(hour=9, minute=0, second=0, microsecond=0).isoformat()
    print(f"Journeys leaving {at}")
    all_ok = True
    for start, end in JOURNEYS:
        plan = {"from": location(start), "to": location(end), "at": at}
        _, first = query(client, PLAN, **plan)
        data, again = query(client, PLAN, **plan)
        options = [edge["node"] for edge in data["planConnection"]["edges"]]
        options = [o for o in options if any(leg["mode"] != "WALK" for leg in o["legs"])]
        print(f"{start} to {end}: {len(options)} options, {first:.2f} s then {again:.2f} s")
        for option in options:
            legs = ", ".join(describe(leg) for leg in option["legs"])
            print(
                f"   {option['duration'] // 60} min, {option['numberOfTransfers']} changes: {legs}"
            )
        all_ok = all_ok and bool(options)
    return all_ok


def feed_predictions(client: httpx.Client) -> dict[tuple[str, str], int]:
    """(trip, stop) -> predicted arrival in the next 25 minutes, straight from the live feed."""
    updaters = json.loads(Path("otp/router-config.json").read_text())["updaters"]
    url = next(u["url"] for u in updaters if u["type"] == "stop-time-updater")
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(client.get(url).raise_for_status().content)
    now = time.time()
    print(f"Live feed is {now - feed.header.timestamp:.0f} s old, {len(feed.entity)} updates")
    return {
        (f"bus:{entity.trip_update.trip.trip_id}", f"bus:{stop.stop_id}"): stop.arrival.time
        for entity in feed.entity
        for stop in entity.trip_update.stop_time_update
        if now + 60 < stop.arrival.time < now + 1500
    }


def check_live_buses(client: httpx.Client) -> bool:
    predicted = feed_predictions(client)
    stops = sorted({stop for _, stop in predicted})
    stops = stops[:: max(1, len(stops) // 300)]
    data, seconds = query(client, ARRIVALS, stops=stops)
    rows = [(stop, t) for stop in data["stops"] for t in stop["stoptimesWithoutPatterns"]]
    live = [(stop, t) for stop, t in rows if t["realtime"]]
    moved = [(stop, t) for stop, t in live if t["realtimeArrival"] != t["scheduledArrival"]]
    gaps = [
        abs(t["serviceDay"] + t["realtimeArrival"] - predicted[t["trip"]["gtfsId"], stop["gtfsId"]])
        for stop, t in live
        if (t["trip"]["gtfsId"], stop["gtfsId"]) in predicted
    ]
    print(f"Arrivals in the next 30 minutes at {len(stops)} stops ({seconds:.1f} s to ask)")
    print(f"   {len(rows)} arrivals, {len(live)} live, {len(moved)} differ from the timetable")
    print(f"   {sum(g <= 60 for g in gaps)} of {len(gaps)} within a minute of the live feed")
    for stop, t in moved[:: max(1, len(moved) // 5)][:5]:
        minutes = (t["realtimeArrival"] - t["scheduledArrival"]) / 60
        number = t["trip"]["route"]["shortName"]
        print(f"   bus {number} at {stop['name']}: {minutes:+.0f} min against the timetable")
    return bool(live) or not predicted


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    with httpx.Client(timeout=60) as client:
        if not check_journeys(client):
            sys.exit("Some journeys have no route")
        if "--no-bus" not in sys.argv and not check_live_buses(client):
            sys.exit("The live feed has buses, but OTP shows none as live")


if __name__ == "__main__":
    main()
