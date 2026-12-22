"""Download the Mumbai GTFS feeds and the map extract into data/raw/<date>/.

    uv run python -m pipeline.download            # feeds and map
    uv run python -m pipeline.download --feeds    # feeds only

Each GTFS feed is checked against the checksum its publisher lists.
"""

import hashlib
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import httpx

CATALOG = "https://raw.githubusercontent.com/reclaimchennai/India_GTFS/main/feeds.json"
MAP_URL = "https://download.geofabrik.de/asia/india/western-zone-latest.osm.pbf"

# our short name -> id in the publisher's catalog
FEEDS = {"bus": "mumbai", "metro": "mumbai-india-metro", "rail": "mumbai-suburban"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(url: str, dest: Path, expected_sha: str | None = None) -> str:
    if dest.exists() and (expected_sha is None or sha256(dest) == expected_sha):
        return f"{dest.name}: already downloaded"
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    with httpx.stream("GET", url, follow_redirects=True, timeout=60) as response:
        response.raise_for_status()
        with part.open("wb") as f:
            for chunk in response.iter_bytes(1 << 20):
                f.write(chunk)
    if expected_sha and sha256(part) != expected_sha:
        raise ValueError(f"{dest.name}: checksum does not match the publisher's")
    part.replace(dest)
    checked = "checksum ok" if expected_sha else "no checksum published"
    return f"{dest.name}: {dest.stat().st_size / 1e6:.1f} MB, {checked}"


def load_catalog() -> dict[str, dict]:
    body = httpx.get(CATALOG, follow_redirects=True, timeout=30).raise_for_status().json()
    feeds = body["feeds"] if isinstance(body, dict) else body
    return {feed["id"]: feed for feed in feeds}


def main() -> None:
    out = Path("data/raw") / date.today().isoformat()
    catalog = load_catalog()
    jobs = []
    for name, feed_id in FEEDS.items():
        feed = catalog[feed_id]
        print(f"{name}: valid {feed['service_start']} to {feed['service_end']}", flush=True)
        jobs.append((feed["download"], out / name / f"{name}.gtfs.zip", feed["sha256"]))
    if "--feeds" not in sys.argv:
        jobs.append((MAP_URL, out / "map" / "western-zone.osm.pbf", None))
    with ThreadPoolExecutor(len(jobs)) as pool:
        for line in pool.map(lambda job: fetch(*job), jobs):
            print(line, flush=True)


if __name__ == "__main__":
    main()
