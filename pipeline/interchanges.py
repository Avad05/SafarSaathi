"""Correct the walk between stations where OpenTripPlanner takes people the long way round.

Some stops sit on a piece of path that OpenStreetMap doesn't join to the rest, so OTP starts from
somewhere else. At Andheri that made it 12 minutes from the metro to the trains.

The right walks, in minutes from platform to platform, are in otp/interchanges.csv. "map" means the
length of the footpaths and bridges on the map at walking speed, rounded up, and 2 minutes more to
get down to an underground station. Don't add time for finding the way: OTP allows 2 minutes for
every change. If you time a walk, change it there, write "walked" as the source, and build the graph
again.
"""

import csv
import io
import math
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

INTERCHANGES = Path("otp/interchanges.csv")
METRO_ACCESS = 2  # minutes OTP adds itself between the street and a metro platform
METRES_PER_MINUTE = 80  # OTP walks at 1.33 m/s
AROUND = 0.006  # degrees of map to look at, about 600 m
FIRST_ID = 10**11  # far above the IDs in the map, which are numbered from 1
WIDEST = 10  # metres a link may stray from the straight line
NOT_FOR_WALKING = {
    "motorway", "motorway_link", "trunk", "trunk_link", "construction", "proposed",
}  # fmt: skip
Point = tuple[float, float]
Box = tuple[float, float, float, float]


def metres(a: Point, b: Point) -> float:
    north, east = (a[0] - b[0]) * 111_200, (a[1] - b[1]) * 111_200
    return math.hypot(north, east * math.cos(math.radians(a[0])))


def link(a: Point, b: Point, minutes: float) -> list[Point]:
    """A zigzag from a to b, long enough to take this many minutes. OTP only knows lengths."""
    straight, length = metres(a, b), minutes * METRES_PER_MINUTE
    if length <= straight:
        raise ValueError(f"{straight:.0f} m can't be walked in {minutes} minutes")
    turns = 2 * math.ceil(math.sqrt(length**2 - straight**2) / WIDEST / 2)
    aside = math.sqrt(length**2 - straight**2) / turns
    shrink = math.cos(math.radians(a[0]))
    north, east = b[0] - a[0], (b[1] - a[1]) * shrink
    size = math.hypot(north, east)
    across = (-east / size * aside / 111_200, north / size * aside / 111_200 / shrink)
    points = []
    for i in range(turns + 1):
        along, out = i / turns, i % 2
        points.append(
            (
                a[0] + (b[0] - a[0]) * along + across[0] * out,
                a[1] + (b[1] - a[1]) * along + across[1] * out,
            )
        )
    return points


def nearest_path(map_xml: str, point: Point) -> str:
    """The closest map node on a path that leads somewhere, not on a loose piece."""
    root = ET.fromstring(map_xml)
    nodes = {n.get("id"): (float(n.get("lat")), float(n.get("lon"))) for n in root.iter("node")}
    joined = defaultdict(set)
    for way in root.iter("way"):
        tags = {t.get("k"): t.get("v") for t in way.iter("tag")}
        if tags.get("highway", "motorway") in NOT_FOR_WALKING or tags.get("foot") == "no":
            continue
        if tags.get("access") in ("no", "private"):
            continue
        ids = [nd.get("ref") for nd in way.iter("nd") if nd.get("ref") in nodes]
        for a, b in pairwise(ids):
            joined[a].add(b)
            joined[b].add(a)
    left, largest = set(joined), set()
    while left:
        piece, edge = set(), [left.pop()]
        while edge:
            node = edge.pop()
            piece.add(node)
            edge += joined[node] - piece
        left -= piece
        largest = max(largest, piece, key=len)
    return min(largest, key=lambda n: metres(nodes[n], point))


def stops(raw: Path) -> dict[str, Point]:
    found = {}
    for feed in ("rail", "metro"):
        with zipfile.ZipFile(raw / feed / f"{feed}.gtfs.zip") as z:
            for s in csv.DictReader(io.TextIOWrapper(z.open("stops.txt"), "utf-8-sig")):
                found[f"{feed}:{s['stop_id']}"] = float(s["stop_lat"]), float(s["stop_lon"])
    return found


def interchanges() -> list[dict]:
    with INTERCHANGES.open(encoding="utf-8") as file:
        return [row | {"minutes": float(row["minutes"])} for row in csv.DictReader(file)]


def links_xml(raw: Path, cut_map: Callable[[list[Box]], list[str]]) -> str:
    """Every link as OpenStreetMap XML, joined to the paths around it. `cut_map` returns the map
    inside each west, south, east, north box."""
    places, rows, root = stops(raw), interchanges(), ET.Element("osm", version="0.6")
    nodes, ways, ends = [], [], []

    def add_way(*refs: str) -> None:
        way = ET.Element("way", id=str(FIRST_ID + len(ways)), version="1")
        for ref in refs:
            ET.SubElement(way, "nd", ref=ref)
        ET.SubElement(way, "tag", k="highway", v="footway")
        ways.append(way)

    for row in rows:
        a, b, refs = places[row["from"]], places[row["to"]], []
        added = METRO_ACCESS * f"{row['from']} {row['to']}".count("metro:")
        for lat, lon in link(a, b, row["minutes"] - added):
            refs.append(str(FIRST_ID + len(nodes)))
            place = {"id": refs[-1], "version": "1", "lat": f"{lat:.7f}", "lon": f"{lon:.7f}"}
            nodes.append(ET.Element("node", place))
        add_way(*refs)
        ends += [(a, refs[0]), (b, refs[-1])]
    boxes = [(p[1] - AROUND, p[0] - AROUND, p[1] + AROUND, p[0] + AROUND) for p, _ in ends]
    for (point, ref), map_xml in zip(ends, cut_map(boxes), strict=True):
        add_way(ref, nearest_path(map_xml, point))
    root.extend(nodes + ways)
    return ET.tostring(root, encoding="unicode")
