import csv
import zipfile

import pytest

from app.stops import landmarks
from app.stops.landmarks import Landmarks
from app.stops.resolver import Stations
from pipeline.build_places import row, service, without_repeats

# English, Hindi, other names, latitude, longitude, how well known
PLACES = [
    ("Powai", "पवई", "", 19.1187, 72.9073, 3),
    ("Marine Drive", "", "", 18.9320, 72.8230, 2),
    ("Wankhede Stadium", "", "", 18.9389, 72.8258, 3),
    ("Indian Institute of Technology Bombay", "", "IIT Bombay;IITB", 19.1334, 72.9133, 3),
    ("Technological Institute (VJTI)", "", "", 19.0218, 72.8559, 3),
    ("Kalina", "", "", 19.0760, 72.8610, 3),
    ("Cama Hospital", "", "", 18.9420, 72.8330, 3),
    ("Tate Hospital", "", "", 19.4200, 72.8200, 1),
    ("MMK College", "", "", 19.0640, 72.8350, 1),
    ("Shiv Temple Road", "", "", 19.0000, 72.8400, 1),
    ("Shiv Temple Road", "", "", 19.2000, 72.9700, 1),
    ("Far Away Fort", "", "", 18.0000, 72.0000, 3),
]


@pytest.fixture
def places(tmp_path):
    path = tmp_path / "places.csv"
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["en", "hi", "mr", "others", "lat", "lon", "rank"])
        writer.writerows([en, hi, "", others, *rest] for en, hi, others, *rest in PLACES)
    return path


@pytest.mark.parametrize(
    ("asked", "found"),
    [
        ("powai", "Powai"),
        ("पवई", "Powai"),
        ("Powaii", "Powai"),
        ("मरीन ड्राइव", "Marine Drive"),
        ("मरीन ड्राईव्ह", "Marine Drive"),
        ("Wankhede", "Wankhede Stadium"),
        ("IIT", "Indian Institute of Technology Bombay"),
        ("iitb", "Indian Institute of Technology Bombay"),
        ("VJTI", "Technological Institute (VJTI)"),
        # A wrong place is worse than none
        ("KEM Hospital", None),
        ("Tata Hospital", None),
        ("my college", None),
        ("hospital", None),
        ("Shiv Temple Road", None),  # there are two, far apart
        ("Pune", None),
    ],
)
def test_places_are_found_but_never_guessed_wildly(places, asked, found):
    spot = Landmarks(places).find(asked)
    assert (spot and spot.names["en"]) == found


def test_no_list_of_places_yet(tmp_path):
    assert Landmarks(tmp_path / "none.csv").find("Powai") is None


STATIONS = {
    "rail": [
        ("KJRD", "Kanjur Marg", 19.1287, 72.9280),
        ("VK", "Vikhroli", 19.1110, 72.9280),
        ("KLVA", "Kalwa", 19.1960, 72.9970),
        ("MMCT", "Mumbai Central", 18.9690, 72.8190),
    ],
    "metro": [("saki", "Saki Naka", 19.1030, 72.8880)],
}


@pytest.fixture
def stations(places, tmp_path) -> Stations:
    for feed, stops in STATIONS.items():
        folder = tmp_path / "2026-12-24" / feed
        folder.mkdir(parents=True)
        lines = [",".join(map(str, stop)) for stop in stops]
        with zipfile.ZipFile(folder / f"{feed}.gtfs.zip", "w") as z:
            z.writestr("stops.txt", "\n".join(["stop_id,stop_name,stop_lat,stop_lon", *lines]))
            z.writestr("translations.txt", "table_name,record_id,language,translation\n")
    return Stations(tmp_path, places)


def test_the_start_of_a_name_is_enough(stations):
    assert stations.find("Kanjur").stops == ("rail:KJRD",)
    assert stations.find("kanjoor").stops == ("rail:KJRD",)
    assert stations.find("Mumbai") is None  # not Mumbai Central


def test_a_place_of_its_own_is_not_a_misspelt_station(stations):
    assert stations.find("Kalina") is None
    assert stations.find("Kalwaa").stops == ("rail:KLVA",)


def test_nearest_stations(stations):
    near = stations.near("Powai")
    assert set(near.stops) == {"rail:KJRD", "rail:VK", "metro:saki"}  # not Kalwa
    assert near.spot.name("hi") == "पवई"
    assert near.spot.name("mr") == "Powai"  # no Marathi name on the map
    assert stations.near("Powai", "metro").stops == ("metro:saki",)
    assert stations.near("Far Away Fort") is None


def test_map_features_become_places():
    feature = {
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[72.8, 19.0], [72.9, 19.0], [72.9, 19.2]]],
        },
        "properties": {"name": "पवई", "name:en": "Powai", "place": "suburb", "alt_name": "A;B"},
    }
    found = row(feature)
    assert (found["en"], found["lat"], found["lon"]) == ("Powai", "19.10000", "72.85000")
    assert (found["others"], found["rank"]) == ("A;B;पवई", 3)
    feature["properties"] = {"place": "suburb"}
    assert row(feature) is None  # no name


def test_nicknames_point_to_names_on_the_map():
    if landmarks.PLACES.exists():
        known = Landmarks()
        assert [n for n in landmarks.NICKNAMES if not known.exact(n)] == []


def feature(name="", lat=19.0, lon=72.88, **tags) -> dict:
    return {
        "properties": {"name": name, **tags},
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
    }


@pytest.mark.parametrize(
    "name, amenity, kept",
    [
        ("KEM Hospital", "hospital", True),
        ("Dadar Police Station", "police", True),
        ("chaitra cafe", "police", False),
        ("Marol Police Camp", "police", False),
        ("Powai Dental Clinic", "hospital", False),
        ("Ojas Eye Hospital", "hospital", False),
        ("Naval Hospital", "hospital", False),
        ("Thyrocare Aarogyam Center", "hospital", False),
        ("", "toilets", True),
    ],
)
def test_only_services_anyone_can_use(name, amenity, kept):
    assert bool(service(feature(name, amenity=amenity))) == kept


def test_a_service_mapped_twice_is_kept_once():
    twice = [
        feature("Vishnu Nagar Police Station", 19.21907, 73.08683, amenity="police"),
        feature("Vishnunagar Police Station", 19.21921, 73.08674, amenity="police"),
        feature("Dombivli Police Station", 19.23, 73.08, amenity="police"),
    ]
    assert len(without_repeats([service(f) for f in twice])) == 2


def test_toilets_without_a_name_are_not_one_toilet():
    toilets = [feature("", 19.0 + n / 1000, amenity="toilets") for n in range(3)]  # 110 m apart
    assert len(without_repeats([service(f) for f in toilets])) == 3
