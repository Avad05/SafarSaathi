"""Areas and landmarks people name instead of a station, such as Powai or Gateway of India.

They come from OpenStreetMap: see pipeline/build_places.py.
"""

import csv
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher, get_close_matches
from pathlib import Path

from app.stops.bus_names import alike, sound, words
from app.stops.text import normalise

PLACES = Path("data/places.csv")
SAME_PLACE_KM = 2.5  # one name this far apart is two places, and we can't tell which they mean
KNOWN = 2  # rank from which part of a name is enough: "Wankhede" for Wankhede Stadium

# What people say -> the name on the map
NICKNAMES = {
    "iit": "IIT Bombay", "iit mumbai": "IIT Bombay", "आईआईटी": "IIT Bombay",
    "आयआयटी": "IIT Bombay", "hiranandani": "Hiranandani Gardens",
    "hiranandani powai": "Hiranandani Gardens", "phoenix mall": "High Street Phoenix",
    "phoenix": "High Street Phoenix", "फिनिक्स मॉल": "High Street Phoenix",
    "फीनिक्स मॉल": "High Street Phoenix", "फिनिक्स": "High Street Phoenix", "film city": "Mumbai Film City",
    "aarey colony": "Aarey Milk Colony", "aarey": "Aarey Milk Colony", "कुलाबा": "Colaba",
    "byculla zoo": "Rani Baug", "rani bagh": "Rani Baug", "taj hotel": "The Taj Mahal Palace",
    "taj mahal hotel": "The Taj Mahal Palace", "bombay high court": "Mumbai High Court",
    "high court": "Mumbai High Court", "lalbaugcha raja": "Lalbaug", "nesco": "Nesco IT Park",
    "jj hospital": "Grant Medical College and Sir Jamshedjee Jeejeebhoy Group of Hospitals",
    "tata hospital": "Tata Memorial Hospital", "tata memorial": "Tata Memorial Hospital",
    "jijamata udyan": "Rani Baug", "हिरानंदानी": "Hiranandani Gardens", "chowpatty": "Girgaum Chowpatty Beach",
    "girgaon chowpatty": "Girgaum Chowpatty Beach",
    # Famous sights, by the names people use in Hindi and Marathi
    "juhu chowpatty": "Juhu Beach", "राणीची बाग": "Rani Baug", "घारापुरी": "Elephanta Caves",
    "घारापुरी लेणी": "Elephanta Caves", "एलिफेंटा": "Elephanta Caves",
    "एलिफेंटा की गुफाएँ": "Elephanta Caves", "elephanta": "Elephanta Caves",
    "elephanta island": "Elephanta Caves", "क्रॉफर्ड मार्केट": "Crawford Market",
    "क्रॉफ़र्ड मार्केट": "Crawford Market", "bandra bandstand": "Bandstand",
    "bandstand bandra": "Bandstand", "बांद्रा किल्ला": "Bandra Fort", "वांद्रे किल्ला": "Bandra Fort",
    "बांद्रा का किला": "Bandra Fort", "हँगिंग गार्डन": "Hanging Gardens", "हैंगिंग गार्डन": "Hanging Gardens",
    "hanging garden": "Hanging Gardens",
    "नेहरू सायन्स सेंटर": "Nehru Science Centre", "नेहरू साइंस सेंटर": "Nehru Science Centre",
    "एस्सेल वर्ल्ड": "Essel World", "pagoda": "Global Pagoda", "पॅगोडा": "Global Pagoda",
    "पगोडा": "Global Pagoda", "फिल्म सिटी": "Mumbai Film City", "banganga": "Banganga Tank",
    "बाणगंगा": "Banganga Tank", "वरळी सी फेस": "Worli Seaface", "वरली सी फेस": "Worli Seaface",
    "फ्लोरा फाउंटन": "Flora Fountain", "फ्लोरा फाउंटेन": "Flora Fountain",
    "babulnath temple": "Babulnath", "बाबुलनाथ": "Babulnath", "बाबुलनाथ मंदिर": "Babulnath",
    "mumbadevi": "Shree Mumbadevi Temple", "mumbadevi temple": "Shree Mumbadevi Temple",
    "mumba devi": "Shree Mumbadevi Temple", "मुंबादेवी": "Shree Mumbadevi Temple",
    "मुंबादेवी मंदिर": "Shree Mumbadevi Temple", "powai lake": "Powai Lake Viewpoint",
    "पवई तलाव": "Powai Lake Viewpoint", "पवई लेक": "Powai Lake Viewpoint", "येऊर": "Yeoor",
}  # fmt: skip
# Words that are in too many names to say which place is meant
GENERIC = {
    "hospital", "college", "school", "university", "institute", "mall", "market", "temple",
    "mandir", "masjid", "church", "park", "garden", "ground", "beach", "bus", "stop", "station",
    "depot", "road", "rd", "marg", "nagar", "chowk", "naka", "village", "gaon", "colony", "society",
    "complex", "building", "tower", "office", "shop", "center", "centre", "city", "east", "west",
    "e", "w", "the", "of", "my", "near", "and", "new", "old", "mumbai", "navi", "home", "lower",
    "upper", "मंदिर", "बाजार", "मुंबई", "गाव", "गांव", "गाँव", "नवी",
}  # fmt: skip


@dataclass(frozen=True)
class Spot:
    names: dict[str, str] = field(hash=False)  # language -> name
    lat: float
    lon: float
    rank: int  # 3 is best known

    def name(self, language: str) -> str:
        return self.names.get(language) or self.names["en"]


PIN = "my location"  # stands for the location they shared, which is never put in a question
HERE = {
    PIN, "my current location", "current location", "location", "here", "me", "near me",
    "यहाँ", "यहां", "यहीं", "मेरी लोकेशन", "मेरा स्थान", "इथे", "इथून", "येथे", "येथून", "माझे लोकेशन",
    "माझे ठिकाण", "yahan", "yaha", "ithe", "ithun",
}  # fmt: skip


YOUR_LOCATION = {"en": "Your location", "hi": "आपकी लोकेशन", "mr": "तुमचे लोकेशन"}


def pin(lat: float, lon: float, title: str | None = None) -> Spot:
    """A location someone shared. It has a title if they picked a place on the map."""
    return Spot({"en": title} if title else YOUR_LOCATION, lat, lon, 3)


def is_here(name: str | None) -> bool:
    return bool(name) and " ".join(name.lower().split()) in HERE


def km(a: tuple[float, float], b: tuple[float, float]) -> float:
    north, east = (a[0] - b[0]) * 111.2, (a[1] - b[1]) * 111.2
    return math.hypot(north, east * math.cos(math.radians(a[0])))


def ways_to_say(name: str) -> list[str]:
    """ "Veermata Jijabhai Technological Institute (VJTI)" is known by either part."""
    parts = [name, re.sub(r"\(.*?\)", " ", name), *re.findall(r"\((.*?)\)", name)]
    return [part.strip() for part in parts if part.strip()]


def telling(name: str) -> list[str]:
    """The words that say which place it is: "tata" for Tata Hospital."""
    return [word for word in words(name) if word not in GENERIC]


class Landmarks:
    def __init__(self, path: Path = PLACES):
        self._exact: dict[str, list[Spot]] = defaultdict(list)
        self._starts: dict[str, list[Spot]] = defaultdict(list)
        self._sounds: dict[str, list[tuple[str, Spot]]] = defaultdict(list)
        if not path.exists():
            return
        with path.open(encoding="utf-8", newline="") as file:
            for row in csv.DictReader(file):
                self._add(row)

    def _add(self, row: dict) -> None:
        names = {language: row[language] for language in ("en", "hi", "mr") if row[language]}
        spot = Spot(names, float(row["lat"]), float(row["lon"]), int(row["rank"]))
        others = row["others"].split(";") if row["others"] else []
        for name in dict.fromkeys(
            way for n in [*names.values(), *others] for way in ways_to_say(n)
        ):
            if not telling(name):
                continue
            self._exact[normalise(name)].append(spot)
            heard = _heard(name)
            self._sounds[sound(heard)].append((heard, spot))
            parts = name.split()
            for count in range(1, len(parts)) if spot.rank >= KNOWN else ():
                self._starts[normalise(" ".join(parts[:count]))].append(spot)

    def exact(self, name: str) -> Spot | None:
        name = NICKNAMES.get(" ".join(name.lower().split()), name)
        key = normalise(name)
        # If two places have it, take the one it is the real name of
        return _one(
            sorted(self._exact.get(key, []), key=lambda s: key not in normalise(s.names["en"]))
        )

    def has(self, name: str) -> bool:
        """Whether any place has this very name, even if we can't tell which one they mean."""
        return normalise(name) in self._exact

    def at(self, lat: float, lon: float) -> Spot | None:
        """The place that is exactly here."""
        spots = (spot for same in self._exact.values() for spot in same)
        return next((s for s in spots if km((lat, lon), (s.lat, s.lon)) < 0.003), None)

    def find(self, name: str) -> Spot | None:
        """The place with this name, or the closest name. Nothing rather than a wild guess."""
        key = normalise(name)
        if spot := self.exact(name):
            return spot
        if len(key) < 4 or key in self._exact or not telling(name):
            return None  # too short to guess, or several places have this very name
        if spot := _one(self._starts.get(key, [])):
            return spot
        if not name.isascii():
            # Many places have no Hindi or Marathi name on the map, so compare by sound
            heard = _heard(name)
            near = [
                spot for other, spot in self._sounds.get(sound(heard), []) if alike(heard, other)
            ]
            return _one(near) if len(sound(heard)) > 3 else None
        distinct = "".join(telling(name))
        if len(distinct) > 4:
            for other in get_close_matches(key, self._exact, 3, 0.88):
                spot = _one(self._exact[other])
                if spot and any(
                    SequenceMatcher(None, distinct, "".join(telling(way))).ratio() >= 0.85
                    for way in ways_to_say(spot.names["en"])
                ):
                    return spot
        return None


def _heard(name: str) -> str:
    return "".join(words(name)).replace("व्ह", "व")  # Marathi writes "v" as व्ह


def _one(spots: list[Spot]) -> Spot | None:
    """The best known, unless equally known places are far apart."""
    if not spots:
        return None
    best = max(spot.rank for spot in spots)
    spots = [spot for spot in spots if spot.rank == best]
    first = spots[0]
    if any(km((first.lat, first.lon), (s.lat, s.lon)) > SAME_PLACE_KM for s in spots):
        return None
    return first
