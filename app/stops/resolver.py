"""Turn a place name, as someone typed or said it, into stations. Bus stops are in bus_names.py."""

import csv
import io
import re
import unicodedata
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from difflib import get_close_matches
from pathlib import Path

FEEDS = {"rail": "train", "metro": "metro"}

# Names people use that the feeds don't have
NICKNAMES = {
    "rail:CSMT": ["csmt", "cst", "vt", "mumbai cst", "victoria terminus", "सीएसटी", "सीएसएमटी"],
    "rail:MMCT": ["bombay central", "मुंबई सेंट्रल"],
    "rail:PBHD": ["elphinstone road", "elphinstone"],
    "rail:GTBN": ["gtb nagar"],
    "rail:BEPR": ["belapur", "बेलापूर", "बेलापुर"],
    "rail:SWDV": ["seawoods"],
    "rail:MSD": ["masjid bunder", "masjid bandar", "मस्जिद बंदर", "मशीद बंदर"],
    "metro:csmt": ["cst", "vt", "सीएसटी", "सीएसएमटी"],
    "metro:csmia_t1": ["t1", "terminal 1", "airport t1", "domestic airport", "airport"],
    "metro:csmia_t2": ["t2", "terminal 2", "airport t2", "international airport", "airport"],
}
EXTRA_WORDS = r"\b(railway|station|stn|metro|junction|jn|road|rd)\b|स्टेशन|स्थानक|मेट्रो|जंक्शन|रोड"
DIRECTIONS = r"\b(east|west|e|w)\b|पूर्व|पश्चिम|वेस्ट|ईस्ट"


@dataclass(frozen=True)
class Place:
    """One place. Several stops when it has several stations, such as Dadar."""

    stops: tuple[str, ...]


def normalise(name: str) -> str:
    """Letters, vowel signs and digits only, so "Kanjur Marg" and "kanjurmarg" are the same."""
    text = unicodedata.normalize("NFKD", name.lower()).replace("ँ", "ं").replace("़", "")
    return "".join(c for c in text if unicodedata.category(c)[0] in "LNM" and c != "\u0301")


def spellings(name: str) -> list[str]:
    """The name itself first, then looser versions of it."""
    short = re.sub(EXTRA_WORDS, " ", name.lower())
    found = [normalise(text) for text in (name, short, re.sub(DIRECTIONS, " ", short))]
    return [text for text in dict.fromkeys(found) if text]


def variants(name: str) -> list[str]:
    """ "D.N. Nagar / Andheri (West)" is known by either half."""
    return [name, *name.split("/")] if "/" in name else [name]


class Stations:
    def __init__(self, raw: Path = Path("data/raw")):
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
            self.names[f"{feed}:{t['record_id']}"][t["language"]] = t["translation"]
        for stop in stops:
            stop_id = f"{feed}:{stop['stop_id']}"
            self._by_english.setdefault(stop["stop_name"], self.names[stop_id])
            if stop["stop_id"] in platforms:
                continue  # its station stands for it
            known = [v for name in self.names[stop_id].values() for v in variants(name)]
            for name in known + NICKNAMES.get(stop_id, []):
                for level, text in enumerate(spellings(name)):
                    if stop_id not in self._index[mode][level][text]:
                        self._index[mode][level][text].append(stop_id)

    def find(self, name: str, mode: str = "any") -> Place | None:
        """Stations with this name. For mode "any", train and metro stations together."""
        modes = [mode] if mode in self._index else list(self._index)
        for match in (self._exact, self._close):
            stops = [stop for m in modes for stop in match(name, m)]
            if stops:
                return Place(tuple(dict.fromkeys(stops)))
        return None

    def _exact(self, name: str, mode: str) -> list[str]:
        for text in spellings(name):
            for level in self._index[mode]:
                if text in level:
                    return level[text]
        return []

    def _close(self, name: str, mode: str) -> list[str]:
        known = {text: stops for level in self._index[mode] for text, stops in level.items()}
        for text in spellings(name):
            if close := get_close_matches(text, known, n=1, cutoff=0.85):
                return known[close[0]]
        return []

    def name(self, stop_id: str, language: str) -> str:
        names = self.names[stop_id]
        return names.get(language, names["en"])

    def translate(self, english: str, language: str) -> str:
        """A station name that arrived in English, such as where a train is going."""
        return self._by_english.get(english, {}).get(language, english)


def _rows(z: zipfile.ZipFile, name: str) -> list[dict]:
    return list(csv.DictReader(io.TextIOWrapper(z.open(name), "utf-8-sig")))
