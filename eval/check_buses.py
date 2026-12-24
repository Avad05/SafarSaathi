"""Compare our bus times with the live feed right now. Run it at different hours, above all at rush hour.

    uv run python -m eval.check_buses

Prints averages only: single bus positions belong to the operators, so nothing is saved.
"""

import asyncio
import statistics
import time
from array import array
from datetime import datetime

from app.transit.buses import SPEED_KMH, Buses
from app.transit.otp import IST


async def main() -> None:
    buses = Buses()
    db = buses._open()
    live = await buses._updates()
    now = datetime.now(IST)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    speeds, waits, rides, timetable_rides = [], [], [], []
    timetable, running, tracked = {}, 0, 0
    clock = now.timestamp() - midnight
    for trip, pattern, blob in db.execute("SELECT id, pattern, times FROM trips"):
        times = array("i", blob)
        if trip in live:
            timetable[trip] = pattern, times
        if trip.startswith("best") and times[0] <= clock <= times[-1]:
            running += 1
            tracked += trip in live
    for trip, stops in live.items():
        ahead = {stop: at for stop, at in stops.items() if at > time.time()}
        if trip not in timetable or len(ahead) < 5:
            continue
        pattern, times = timetable[trip]
        calls = db.execute(
            "SELECT stop, seq, km FROM calls WHERE pattern = ? ORDER BY seq", (pattern,)
        )
        calls = [call for call in calls if call[0] in ahead]
        (first, a, start), (last, b, end) = calls[0], calls[-1]
        minutes = (ahead[last] - ahead[first]) / 60
        if minutes < 3 or end <= start:
            continue
        speeds.append((end - start) / minutes * 60)
        waits.append((ahead[first] - midnight - times[a]) / 60)
        rides.append((end - start) / SPEED_KMH * 60 / minutes)
        timetable_rides.append((times[b] - times[a]) / 60 / minutes)
    if len(speeds) < 20:
        print(f"Only {len(speeds)} live buses to compare. Try again in the daytime.")
        return

    def within(values, low, high):
        return f"{sum(low <= v <= high for v in values) / len(values):.0%}"

    print(f"{now:%A %H:%M}, {len(speeds)} live buses")
    print(
        f"Speed: median {statistics.median(speeds):.1f} km/h in a straight line (we use {SPEED_KMH})"
    )
    print(
        f"Time at the next stop, against the timetable: median {statistics.median(waits):+.0f} min, "
        f"{within(waits, -5, 5)} within 5 min, {within(waits, -10, 10)} within 10 min"
    )
    print(f"BEST trips on the road by the timetable: {running}, of which {tracked} are live")
    print(f"Travel time within 30% of live: ours {within(rides, 0.7, 1.3)}, ", end="")
    print(f"timetable {within(timetable_rides, 0.7, 1.3)}")


if __name__ == "__main__":
    asyncio.run(main())
