"""Turn a place name, as someone typed or said it, into stations. Bus stops are in bus_names.py."""

import csv
import io
import re
import zipfile
from collections import defaultdict
from copy import copy
from dataclasses import dataclass
from difflib import get_close_matches
from itertools import chain
from pathlib import Path

from app.stops.landmarks import PIN, PLACES, Landmarks, Spot, km
from app.stops.sights import Sight, sights
from app.stops.text import normalise

FEEDS = {"rail": "train", "metro": "metro"}

# One place with a train and a metro station, so every name must find both
CSMT = [
    "csmt", "cst", "vt", "mumbai csmt", "mumbai cst", "mumbai vt", "bombay vt", "victoria terminus",
    "chhatrapati shivaji maharaj terminus", "chhatrapati shivaji terminus", "shivaji terminus",
    "सीएसएमटी", "सीएसटी", "वीटी", "व्हीटी", "मुंबई सीएसएमटी", "मुंबई सीएसटी", "छत्रपती शिवाजी महाराज टर्मिनस",
    "छत्रपति शिवाजी महाराज टर्मिनस", "छत्रपती शिवाजी टर्मिनस", "छत्रपति शिवाजी टर्मिनस",
]  # fmt: skip
NATIONAL_PARK = [
    "national park", "sanjay gandhi national park", "sgnp", "नॅशनल पार्क", "नेशनल पार्क", "राष्ट्रीय उद्यान",
    "संजय गांधी राष्ट्रीय उद्यान",
]  # fmt: skip
# Names people use that the feeds don't have
NICKNAMES = {
    "rail:CSMT": CSMT,
    "rail:MMCT": ["bombay central", "मुंबई सेंट्रल"],
    "rail:PBHD": ["elphinstone road", "elphinstone"],
    "rail:GTBN": ["gtb nagar", "gtb"],
    "metro:gtb_nagar": ["gtb"],
    "rail:VLP": ["parle", "parla", "पार्ले", "पार्ला"],
    "rail:PR": ["kem", "kem hospital", "केईएम", "केईएम हॉस्पिटल"],
    "rail:TKNG": ["ltt", "lokmanya tilak terminus", "kurla terminus"],
    "rail:MX": ["mahalaxmi temple", "mahalaxmi mandir"],
    "rail:BVI": NATIONAL_PARK,
    "metro:rashtriya_udyan": NATIONAL_PARK,
    "metro:siddhivinayak": ["siddhivinayak temple", "siddhivinayak mandir", "सिद्धिविनायक मंदिर"],
    "rail:BEPR": ["belapur", "बेलापूर", "बेलापुर"],
    "rail:SWDV": ["seawoods"],
    "rail:MSD": ["masjid bunder", "masjid bandar", "मस्जिद बंदर", "मशीद बंदर"],
    "metro:csmt": CSMT,
    "metro:csmia_t1": ["t1", "terminal 1", "airport t1", "domestic airport", "airport"],
    "metro:csmia_t2": ["t2", "terminal 2", "airport t2", "international airport", "airport"],
}
EXTRA_WORDS = r"\b(railway|station|stn|metro|junction|jn|road|rd)\b|स्टेशन|स्थानक|मेट्रो|जंक्शन|रोड"
# These start many names, so alone they say nothing: "Mumbai" is not Mumbai Central
VAGUE = {
    "mumbai", "navi", "new", "old", "shri", "chhatrapati", "airport", "the", "lower", "upper",
    "मुंबई", "नवी", "छत्रपति", "छत्रपती", "श्री", "लोअर",
}  # fmt: skip
SAME_PLACE_KM = 1  # a sight farther than this from a station with its name is another place
FARTHEST_KM = 4  # a place farther than this from every station is not one we serve
NEARLY_KM = 1  # stations this much farther than the nearest may have better trains
MOST_NEAR = 2  # of each kind, train and metro
DIRECTIONS = r"\b(east|west|e|w)\b|पूर्व|पश्चिम|वेस्ट|ईस्ट"


@dataclass(frozen=True)
class Place:
    """One place. Several stops when it has several stations, such as Dadar.

    `spot` is the area or landmark they named, if these are only the stations near it.
    """

    stops: tuple[str, ...]
    spot: Spot | None = None


def spellings(name: str) -> list[str]:
    """The name itself first, then looser versions of it."""
    short = re.sub(EXTRA_WORDS, " ", name.lower())
    found = [normalise(text) for text in (name, short, re.sub(DIRECTIONS, " ", short))]
    return [text for text in dict.fromkeys(found) if text]


def variants(name: str) -> list[str]:
    """ "D.N. Nagar / Andheri (West)" is known by either half."""
    return [name, *name.split("/")] if "/" in name else [name]


class Stations:
    def __init__(self, raw: Path = Path("data/raw"), places: Path = PLACES):
        self.landmarks = Landmarks(places)
        self.sights = sights if places.exists() else None
        self.pin: Spot | None = None
        self.where: dict[str, tuple[float, float]] = {}
        # First words of a name: "Kanjur" for Kanjur Marg
        self._starts = {mode: defaultdict(set) for mode in FEEDS.values()}
        self.names: dict[str, dict[str, str]] = {}  # stop ID -> language -> name
        self._by_english: dict[str, dict[str, str]] = {}
        # One index per level of looseness, so "Khar" never loses to "Kharghar"
        self._index = {mode: [defaultdict(list) for _ in range(3)] for mode in FEEDS.values()}
        for feed, mode in FEEDS.items():
            self._load(feed, mode, max(raw.glob(f"*/{feed}/{feed}.gtfs.zip")))

    def _load(self, feed: str, mode: str, path: Path) -> None:
        with zipfile.ZipFile(path) as z:
            stops = _rows(z, "stops.txt")
            translations = [t for t in _rows(z, "translations.txt") if t["table_name"] == "stops"]
        platforms = {s["stop_id"] for s in stops if s.get("parent_station")}
        for stop in stops:
            self.names[f"{feed}:{stop['stop_id']}"] = {"en": stop["stop_name"]}
        for t in translations:
            name = t["translation"].replace("अन्धेरी", "अंधेरी")  # as the trains spell it
            self.names[f"{feed}:{t['record_id']}"][t["language"]] = name
        for stop in stops:
            stop_id = f"{feed}:{stop['stop_id']}"
            self._by_english.setdefault(stop["stop_name"], self.names[stop_id])
            if stop["stop_id"] in platforms:
                continue  # its station stands for it
            if stop.get("stop_lat"):
                self.where[stop_id] = (float(stop["stop_lat"]), float(stop["stop_lon"]))
            known = [v for name in self.names[stop_id].values() for v in variants(name)]
            for name in known:
                parts = name.split()
                for count in range(1, len(parts)):
                    start = " ".join(parts[:count])
                    if start.lower() not in VAGUE and len(start) > 3:
                        self._starts[mode][normalise(start)].add(stop_id)
            for name in known + NICKNAMES.get(stop_id, []):
                for level, text in enumerate(spellings(name)):
                    if stop_id not in self._index[mode][level][text]:
                        self._index[mode][level][text].append(stop_id)

    def with_pin(self, pin: Spot | None) -> "Stations":
        """The same stations, for someone who shared this location."""
        mine = copy(self)
        mine.pin = pin
        return mine

    def spot(self, name: str) -> Spot | None:
        """Where a landmark is, or the location they shared."""
        if name == PIN:
            return self.pin
        sight = self.sight(name)
        return sight.spot if sight else self.landmarks.find(name)

    def sight(self, name: str) -> Sight | None:
        """The famous place with this name, from our own list."""
        if not self.sights or name == PIN:
            return None
        if sight := self.sights.exact(name):
            return sight
        # Amba Devi Temple is a place of its own, not a misspelt Mumbadevi Temple
        known = self.landmarks.has(name) or any(self._exact(name, mode) for mode in self._index)
        return None if known else self.sights.find(name)

    def find(self, name: str, mode: str = "any") -> Place | None:
        """Stations with this name. For mode "any", train and metro stations together."""
        if name == PIN:
            return None
        modes = [mode] if mode in self._index else list(self._index)
        sight = self.sight(name)
        for match in (self._exact, self._start, self._close):
            if match == self._close and (sight or self.landmarks.exact(name)):
                return None  # Kalina is a place of its own, not a misspelt Kalwa
            stops = [stop for m in modes for stop in match(name, m)]
            if sight and stops and self.km(sight.spot, stops[0]) > SAME_PLACE_KM:
                return None  # Mahalaxmi Temple is not at Mahalaxmi station
            if stops:
                return Place(tuple(dict.fromkeys(stops)))
        return None

    def _exact(self, name: str, mode: str) -> list[str]:
        for text in spellings(name):
            for level in self._index[mode]:
                if text in level:
                    return level[text]
        return []

    def _start(self, name: str, mode: str) -> list[str]:
        stops = sorted(self._starts[mode].get(normalise(name), ()))
        return stops if len(stops) == 1 else []

    def _close(self, name: str, mode: str) -> list[str]:
        known = {}
        for level in self._index[mode]:
            for text, stops in level.items():
                known.setdefault(text, stops)  # the stricter level wins: Andheri, not Andheri West
        for text in spellings(name):
            if close := get_close_matches(text, known, n=1, cutoff=0.85):
                return known[close[0]]
        return []

    def near(self, name: str, mode: str = "any") -> Place | None:
        """The stations nearest to an area or landmark with this name, or to their pin."""
        spot = self.spot(name)
        if not spot:
            return None
        near = []
        for feed, kind in FEEDS.items():
            if mode in ("any", kind):
                away = self.nearest(spot, feed)[:MOST_NEAR]
                near.append([(far, s) for far, s in away if far <= away[0][0] + NEARLY_KM])
        near.sort()  # trains or metro first, whichever is nearer
        nearest = near[0][0][0]
        if nearest > FARTHEST_KM:
            return None
        kinds = [kind for kind in near if kind[0][0] <= nearest + NEARLY_KM]
        return Place(tuple(s for _, s in sorted(chain(*kinds))), spot)

    def nearest(self, spot: Spot, feed: str) -> list[tuple[float, str]]:
        """Every station of one feed with its distance in km, nearest first."""
        return sorted((self.km(spot, s), s) for s in self.where if s.startswith(f"{feed}:"))

    def road_km(self, spot: Spot, stop_id: str) -> float:
        """Roads wind, so about a third more than the straight line."""
        return 1.3 * self.km(spot, stop_id)

    def km(self, spot: Spot, stop_id: str) -> float:
        return km((spot.lat, spot.lon), self.where[stop_id])

    def name(self, stop_id: str, language: str) -> str:
        names = self.names[stop_id]
        return names.get(language, names["en"])

    def translate(self, english: str, language: str) -> str:
        """A station name that arrived in English, such as where a train is going."""
        return self._by_english.get(english, {}).get(language, english)


def _rows(z: zipfile.ZipFile, name: str) -> list[dict]:
    return list(csv.DictReader(io.TextIOWrapper(z.open(name), "utf-8-sig")))
