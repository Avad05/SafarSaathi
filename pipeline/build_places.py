"""Build data/places.csv, areas and landmarks from the map, so people needn't name a station,
and data/services.csv, hospitals, police stations and other essential services.

    uv run python -m pipeline.build_places

Data (c) OpenStreetMap contributors, under the Open Database License.
"""

import csv
import json
import re
import sys
from pathlib import Path

from app.stops.landmarks import PLACES, km
from app.stops.services import SERVICES
from pipeline.build_graph import osmium

WANTED = {
    "place": "suburb,neighbourhood,quarter,town,village,locality,hamlet",
    "tourism": "attraction,museum,zoo,theme_park,gallery,viewpoint",
    "amenity": "hospital,university,college,theatre,bus_station,ferry_terminal,courthouse,"
    "place_of_worship,marketplace",
    "shop": "mall,department_store",
    "leisure": "stadium,park,sports_centre,water_park",
    "natural": "beach",
    "historic": "",
    "aeroway": "terminal",
    "landuse": "commercial,industrial,retail",
}
WELL_KNOWN = {"suburb", "town", "quarter"}
KNOWN = {
    "neighbourhood", "village", "locality", "mall", "university", "stadium", "beach", "museum",
    "zoo", "theme_park", "attraction", "retail",
}  # fmt: skip
SERVICE_KINDS = {
    "hospital": "hospital", "police": "police", "fire_station": "fire_station",
    "pharmacy": "pharmacy", "toilets": "toilet", "atm": "atm", "fuel": "petrol",
}  # fmt: skip
# The map calls many clinics, labs and even a cafe "hospital" or "police"
MUST_SAY = {
    "hospital": re.compile(
        r"hospital|medical college|rugn?alaya|रुग्णालय|अस्पताल|हॉस्पिटल", re.IGNORECASE
    ),
    "police": re.compile(r"pol[iu]ce|thana|पोलीस|पुलिस", re.IGNORECASE),
}
# Specialists, and those only for staff
NOT_FOR_ALL = re.compile(
    r"\b(eyes?|netra\w*|dent\w*|matern\w*|wom[ae]n\S*|child\S*|kids?|p(a)?ediatr\w*|babies|baby|ent|skin|"
    r"ivf|fertility|homoe?o\w*|ayur\w*|vet\w*|animals?|pets?|cosmetic|cancer|mental|psych\w*|"
    r"leprosy|ortho\w*|spine|kidney|heart|cardiac|poly-?clinic|clinic|naval|navy|military|inhs|"
    r"iit|railway|barracks?|camp|training|academy|quarters?|commis+ioner\S*|traffic|line)\b",
    re.IGNORECASE,
)
SAME_NAME_KM = 0.3
SAME_SPOT_KM = 0.05
SIDE_BY_SIDE = {"atm", "pharmacy", "hospital"}  # two of these can be next door to each other
OTHER_NAMES = ("name", "alt_name", "short_name", "old_name", "official_name", "loc_name")


def middle(geometry: dict) -> tuple[float, float]:
    """The middle of its box, as latitude and longitude."""
    points = []

    def collect(part: list) -> None:
        if isinstance(part[0], (int, float)):
            points.append(part)
        else:
            for inner in part:
                collect(inner)

    collect(geometry["coordinates"])
    lons, lats = [p[0] for p in points], [p[1] for p in points]
    return (min(lats) + max(lats)) / 2, (min(lons) + max(lons)) / 2


def is_latin(name: str) -> bool:
    return any("a" <= c <= "z" for c in name.lower())


def row(feature: dict) -> dict | None:
    tags = feature["properties"]
    kind = next((tags[key] for key in WANTED if key in tags), None)
    english = next((tags[k] for k in ("name:en", "name") if is_latin(tags.get(k, ""))), None)
    only_service = kind in SERVICE_KINDS and kind != "hospital"
    if not kind or only_service or not english:
        return None
    lat, lon = middle(feature["geometry"])
    rank = 3 if kind in WELL_KNOWN or "wikidata" in tags else 2 if kind in KNOWN else 1
    others = {part.strip() for key in OTHER_NAMES for part in tags.get(key, "").split(";")}
    return {
        "en": english,
        "hi": tags.get("name:hi", ""),
        "mr": tags.get("name:mr", ""),
        "others": ";".join(sorted(others - {english, ""})),
        "lat": f"{lat:.5f}",
        "lon": f"{lon:.5f}",
        "rank": rank,
    }


def service(feature: dict) -> dict | None:
    tags = feature["properties"]
    kind = SERVICE_KINDS.get(tags.get("amenity"))
    names = {"en": tags.get("name:en") or tags.get("name", "")}
    names |= {language: tags.get(f"name:{language}", "") for language in ("hi", "mr")}
    if not kind or tags.get("access") in ("private", "customers", "no"):
        return None
    if kind in MUST_SAY:
        said = " ".join(names.values())
        if not MUST_SAY[kind].search(said) or NOT_FOR_ALL.search(said):
            return None
    if names["en"].isupper() and len(names["en"]) > 5:
        names["en"] = names["en"].title()
    lat, lon = middle(feature["geometry"])
    ward = tags.get("emergency", "") if kind == "hospital" else ""
    return {"kind": kind, **names, "lat": f"{lat:.5f}", "lon": f"{lon:.5f}", "emergency": ward}


def is_repeat(one: dict, other: dict) -> bool:
    """The map can give one place as a point and as a building, or under two spellings."""
    away = km(*((float(r["lat"]), float(r["lon"])) for r in (one, other)))
    names = {r["en"].lower().strip(". ") for r in (one, other)}
    if len(names) == 1 and names != {""}:
        return away < SAME_NAME_KM
    return one["kind"] not in SIDE_BY_SIDE and away < SAME_SPOT_KM


def without_repeats(found: list[dict]) -> list[dict]:
    kept: dict[str, list[dict]] = {}
    # Those with a name first, so that theirs is the one we keep
    for row in sorted(found, key=lambda row: not row["en"]):
        others = kept.setdefault(row["kind"], [])
        if not any(is_repeat(row, other) for other in others):
            others.append(row)
    return [row for others in kept.values() for row in others]


def write(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} places in {path}")


def main() -> None:
    maps = sorted(Path("data/raw").glob("*/map/mumbai.osm.pbf"))
    if not maps:
        sys.exit("No map yet. Run: uv run python -m pipeline.build_graph small metro rail")
    folder = maps[-1].parent
    picked, listed = folder / "places.osm.pbf", folder / "places.geojsonl"
    try:
        wanted = [
            f"nwr/{key}={values}" if values else f"nwr/{key}" for key, values in WANTED.items()
        ]
        wanted.append(f"nwr/amenity={','.join(SERVICE_KINDS)}")
        osmium(folder, "tags-filter", "-o", picked.name, maps[-1].name, *wanted)
        osmium(
            folder, "export", "-f", "geojsonseq", "-x", "print_record_separator=false",
            "-o", listed.name, picked.name,
        )  # fmt: skip
        lines = listed.read_text(encoding="utf-8").splitlines()
    finally:
        picked.unlink(missing_ok=True)
        listed.unlink(missing_ok=True)
    features = [json.loads(line) for line in lines]
    rows = {}
    for found in filter(None, map(row, features)):
        # The map can give one place as a line and as an area
        rows.setdefault((found["en"], found["lat"][:5], found["lon"][:5]), found)
    write(PLACES, list(rows.values()))
    write(SERVICES, without_repeats(list(filter(None, map(service, features)))))


if __name__ == "__main__":
    main()
