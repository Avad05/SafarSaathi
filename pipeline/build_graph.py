"""Build an OpenTripPlanner graph from the newest download, inside Docker.

    uv run python -m pipeline.build_graph full                 # bus, metro and rail
    uv run python -m pipeline.build_graph small metro rail     # a smaller graph, for weak laptops
    uv run python -m pipeline.build_graph full --heap 4g      # Java heap for the build

The graph is written to data/graph/<name>/. Serve it with:
    OTP_GRAPH=<name> docker compose --profile otp up otp
"""

import argparse
import json
import shutil
import subprocess
import time
from pathlib import Path

OTP_IMAGE = "opentripplanner/opentripplanner:2.10.0"
OSMIUM_IMAGE = "safarsaathi-osmium"

# West, south, east, north: Dahanu Road to Khopoli, the full reach of the suburban trains
MUMBAI_REGION = "72.65,18.65,73.60,20.10"


def run(*args: str) -> None:
    subprocess.run(args, check=True)


def osmium(folder: Path, *args: str) -> None:
    run(
        "docker", "run", "--rm", "--memory", "1500m",
        "-v", f"{folder.resolve()}:/map", "-w", "/map", OSMIUM_IMAGE,
        *args, "--overwrite", "--no-progress",
    )  # fmt: skip


def crop_map(source: Path, dest: Path) -> None:
    run("docker", "build", "-q", "-t", OSMIUM_IMAGE, "-f", "pipeline/osmium.Dockerfile", "pipeline")
    # OpenStreetMap IDs are sparse, and cropping needs memory for the whole ID range (over 1.5 GB).
    # Renumbering them first brings the crop down to about 0.4 GB.
    renumbered = dest.with_name(f"renumbered-{dest.name}")
    # Written under another name first, so a failed crop is never mistaken for a finished one
    part = dest.with_name(f"part-{dest.name}")
    osmium(source.parent, "renumber", "-o", renumbered.name, source.name)
    osmium(source.parent, "extract", "--bbox", MUMBAI_REGION, "-o", part.name, renumbered.name)
    renumbered.unlink()
    part.replace(dest)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("feeds", nargs="*", default=["bus", "metro", "rail"])
    parser.add_argument("--heap", default="2200m")
    parser.add_argument("--report", action="store_true", help="write OTP's data report (slow)")
    args = parser.parse_args()

    raw = max(p for p in Path("data/raw").iterdir() if p.is_dir())
    print(f"Using feeds downloaded on {raw.name}", flush=True)
    graph = Path("data/graph") / args.name
    graph.mkdir(parents=True, exist_ok=True)

    cropped = raw / "map" / "mumbai.osm.pbf"
    if not cropped.exists():
        crop_map(raw / "map" / "western-zone.osm.pbf", cropped)
    print(f"Map: {cropped.stat().st_size / 1e6:.1f} MB", flush=True)
    shutil.copy(cropped, graph)
    for feed in args.feeds:
        shutil.copy(raw / feed / f"{feed}.gtfs.zip", graph)

    for name in ("build-config.json", "router-config.json"):
        config = json.loads(Path("otp", name).read_text())
        for key in ("transitFeeds", "updaters"):
            if key in config:
                config[key] = [item for item in config[key] if item["feedId"] in args.feeds]
        if name == "build-config.json" and args.report:
            config["dataImportReport"] = True
        (graph / name).write_text(json.dumps(config, indent=2))

    started = time.monotonic()
    run(
        "docker", "run", "--rm", "--name", "safarsaathi-otp-build",
        "-e", f"JAVA_TOOL_OPTIONS=-Xmx{args.heap}",
        "-v", f"{graph.resolve()}:/var/opentripplanner", OTP_IMAGE, "--build", "--save",
    )  # fmt: skip
    size = (graph / "graph.obj").stat().st_size / 1e6
    print(f"Built {args.name} in {time.monotonic() - started:.0f} s, graph.obj is {size:.0f} MB")


if __name__ == "__main__":
    main()
