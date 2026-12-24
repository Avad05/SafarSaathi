"""Hospitals, police stations and other essential services near a place, from the map.

The map misses some, so replies never say "the nearest", and always give 112 as well.
"""

import csv
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from app.stops.landmarks import Spot, km

SERVICES = Path("data/services.csv")
KINDS = ("hospital", "police", "fire_station", "pharmacy", "toilet", "atm", "petrol")
WITHIN_KM = 5  # in a straight line


@dataclass(frozen=True)
class Service:
    kind: str
    spot: Spot  # its name is empty if the map has none
    emergency: bool  # a hospital the map says has an emergency ward


class Services:
    def __init__(self, path: Path = SERVICES):
        self._path = path

    @cached_property
    def _all(self) -> list[Service]:
        if not self._path.exists():
            return []
        with self._path.open(encoding="utf-8", newline="") as file:
            return [
                Service(
                    row["kind"],
                    Spot(
                        {language: row[language] for language in ("en", "hi", "mr")},
                        float(row["lat"]),
                        float(row["lon"]),
                        1,
                    ),
                    row["emergency"] == "yes",
                )
                for row in csv.DictReader(file)
            ]

    def at(self, kind: str, lat: float, lon: float) -> Service | None:
        return next(
            (s for s in self._all if (s.kind, s.spot.lat, s.spot.lon) == (kind, lat, lon)), None
        )

    def near(self, spot: Spot, kind: str, count: int) -> list[tuple[float, Service]]:
        """The closest few with their distance in km. For hospitals, one has an emergency ward
        if there is one around."""
        here = spot.lat, spot.lon
        away = [(km(here, (s.spot.lat, s.spot.lon)), s) for s in self._all if s.kind == kind]
        found = sorted((a for a in away if a[0] <= WITHIN_KM), key=lambda a: a[0])
        shown = found[:count]
        ward = next((a for a in found if a[1].emergency), None)
        if ward and ward not in shown:
            shown[-1:] = [ward]
        return shown


services = Services()
