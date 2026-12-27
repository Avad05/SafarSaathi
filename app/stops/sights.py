"""Famous places: where they are, when they are open and what they cost.

Everything comes from famous_places.csv, a list that people check and correct. Its "status" says
how sure we are: "official" and "tourism" were read on the place's own site or the government's
tourism site, "open" has no opening hours, "check" and "missing" still need someone to look, and
"closed" is never suggested. A name in "checked_by" makes any row as good as official.
"""

import csv
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from difflib import get_close_matches
from pathlib import Path

from app.stops.landmarks import Spot, km, ways_to_say
from app.stops.text import normalise

FAMOUS = Path(__file__).with_name("famous_places.csv")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
ONE_DAY = re.compile(rf"^({'|'.join(DAYS)}) ([\d:\- ]+)$")
SURE = ("official", "tourism", "open")
KINDS = {  # what people ask for -> kinds of places in the list
    "beach": {"beach", "seafront"},
    "temple": {"temple"},
    "religious": {"temple", "dargah", "church", "buddhist"},
    "museum": {"museum"},
    "nature": {"garden", "nature", "lake", "zoo"},
    "market": {"market"},
    "history": {"landmark", "fort", "caves"},
}
NEARBY_KM = 4  # in a straight line, for "near Colaba"
AT_LEAST = 3  # places. With fewer nearby, look farther
STILL_NEAR_KM = 15
FAME_KM = 1  # a better known place may be this much farther away
DAY_FAME_KM = 3  # and this much when we pick the places for a whole day
MOST_ALIKE = 2  # temples in one list, unless they asked for temples
SHORTEST_VISIT = timedelta(minutes=45)  # less than this before it closes is not worth going
LATE = timedelta(minutes=10)
BETWEEN = timedelta(minutes=25)  # from one place to the next, roughly
TO_GO, PER_KM = timedelta(minutes=15), timedelta(minutes=2)  # from home to the first one
WORTH_KM = 8  # how much farther people go for a place that is one step better known
DAYLIGHT = (time(7), time(18))  # when we suggest places whose hours we don't know

Hours = tuple[tuple[time, time], ...]


@dataclass(frozen=True)
class Sight:
    spot: Spot
    kind: str
    fame: int  # 3 is best known
    kids: bool
    stay: timedelta  # how long people usually need
    fee: int | None  # for an adult from India. None if we don't know
    hours: Hours | None  # None if we don't know them
    by_day: dict[int, Hours] = field(hash=False, compare=False)
    always: bool = False  # a street or a beach
    sure: bool = False  # or else they should check the hours first
    shut: bool = False  # for now, such as for repairs

    def hours_on(self, day: datetime) -> Hours | None:
        return self.by_day.get(day.weekday(), self.hours)

    def closed_on(self, day: datetime) -> bool:
        return self.shut or self.hours_on(day) == ()

    def visit(self, arrives: datetime, stay: timedelta) -> tuple[datetime, str, time | None]:
        """When they can go in, and what is in the way: "closed" that day, it "opens" later, or it
        "closes" before they are done."""
        hours = self.hours_on(arrives)
        if self.closed_on(arrives):
            return arrives, "closed", None
        if self.always or not hours:
            return arrives, "", None
        for opens, closes in hours:
            start = max(arrives, _at(arrives, opens))
            if _at(arrives, closes) - start < min(stay, SHORTEST_VISIT):
                continue
            if start > arrives:
                return start, "opens", opens
            in_time = start + stay <= _at(arrives, closes) + LATE
            return start, "" if in_time else "closes", None if in_time else closes
        return arrives, "closes", hours[-1][1]

    def fits(self, start: datetime, end: datetime) -> bool:
        """Whether they can visit it some time between these two."""
        if self.closed_on(start):
            return False
        if self.always:
            return True
        hours = self.hours_on(start) or (DAYLIGHT,)
        need = min(self.stay, SHORTEST_VISIT)
        return any(
            min(end, _at(start, closes)) - max(start, _at(start, opens)) >= need
            for opens, closes in hours
        )


def _at(day: datetime, when: time) -> datetime:
    return day.replace(hour=when.hour, minute=when.minute, second=0, microsecond=0)


def _hours(text: str) -> Hours:
    """ "08:00-13:00 14:00-20:30" """
    spans = (part.split("-") for part in text.split())
    return tuple((time.fromisoformat(a), time.fromisoformat(b)) for a, b in spans)


def _sight(row: dict) -> Sight:
    names = {"en": row["name"], "hi": row["name_hi"], "mr": row["name_mr"]}
    by_day = {DAYS.index(row["closed"]): ()} if row["closed"] else {}
    if special := ONE_DAY.match(row["other_hours"]):
        by_day[DAYS.index(special[1])] = _hours(special[2])
    return Sight(
        Spot({k: v for k, v in names.items() if v}, float(row["lat"]), float(row["lon"]), 3),
        row["kind"],
        int(row["fame"]),
        row["kids"] == "yes",
        timedelta(minutes=int(row["visit_minutes"])),
        int(row["fee_adult_inr"]) if row["fee_adult_inr"] else None,
        _hours(row["hours"]) or None,
        by_day,
        always=row["status"] == "open" and not row["hours"],
        sure=row["status"] in SURE or bool(row["checked_by"].strip()),
        shut=row["status"] == "closed",
    )


class Sights:
    def __init__(self, path: Path = FAMOUS):
        with path.open(encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        self.all = [_sight(row) for row in rows]
        self.others = [row["also"].split(";") if row["also"] else [] for row in rows]
        self._names: dict[str, Sight] = {}
        for sight, others in zip(self.all, self.others, strict=True):
            for name in [*sight.spot.names.values(), *others]:
                for way in ways_to_say(name):
                    self._names.setdefault(normalise(way), sight)

    def exact(self, name: str) -> Sight | None:
        return self._names.get(normalise(name))

    def find(self, name: str) -> Sight | None:
        """The famous place with this name. Spelling may differ a little."""
        key = normalise(name)
        if sight := self.exact(name):
            return sight
        close = get_close_matches(key, self._names, 1, 0.88) if len(key) > 7 else []
        return self._names[close[0]] if close else None

    def at(self, lat: float, lon: float) -> Sight | None:
        """The place that is exactly here."""
        here = (lat, lon)
        return next((s for s in self.all if km(here, (s.spot.lat, s.spot.lon)) < 0.003), None)

    def suggest(
        self,
        start: datetime,
        end: datetime,
        interest: str | None,
        near: Spot | None,
        most: int,
        reachable: Callable[[Spot], bool],
        time_for: timedelta | None = None,
        home: Spot | None = None,
    ) -> list[Sight]:
        """The best known places that are open then. `time_for` is how long they have for all of
        them, and `home` is where they start from, if we know it."""
        found = [s for s in self.all if _is(s, interest) and s.fits(start, end)]
        if interest is None:
            found = [s for s in found if reachable(s.spot)]
        # The same place twice would look silly: "what is near Juhu Beach?"
        found = [s for s in found if not near or _away(s, near) > 0.15]
        if near:
            found.sort(key=lambda s: _away(s, near) - FAME_KM * s.fame)
            close = [s for s in found if _away(s, near) <= NEARBY_KM]
            if len(close) < AT_LEAST:
                within = [s for s in found if _away(s, near) <= STILL_NEAR_KM]
                close = (within or (found if interest else []))[:AT_LEAST]
            found = close
        elif time_for:
            found = _together(found, home)
        else:
            found.sort(key=lambda s: -s.fame)
        chosen, left = [], time_for
        if home and found and left:
            left -= 2 * (TO_GO + _away(found[0], home) * PER_KM)
        for sight in found:
            alike = sum(one.kind == sight.kind for one in chosen)
            if len(chosen) == most or (alike == MOST_ALIKE and not interest):
                continue
            if left is not None:
                if chosen and left < BETWEEN + sight.stay:
                    continue
                left -= BETWEEN + sight.stay
            chosen.append(sight)
        return chosen


def _is(sight: Sight, interest: str | None) -> bool:
    if interest == "kids":
        return sight.kids
    return interest not in KINDS or sight.kind in KINDS[interest]


def _away(sight: Sight, spot: Spot) -> float:
    return km((sight.spot.lat, sight.spot.lon), (spot.lat, spot.lon))


def _together(found: list[Sight], home: Spot | None) -> list[Sight]:
    """With little time, places close to each other: the best known one that is not too far from
    home, and what is around it."""
    if not found:
        return []
    first = max(found, key=lambda s: s.fame - (_away(s, home) / WORTH_KM if home else 0))
    around = [s for s in found if _away(s, first.spot) <= STILL_NEAR_KM]
    return sorted(
        around, key=lambda s: (s is not first, _away(s, first.spot) - DAY_FAME_KM * s.fame)
    )


sights = Sights()
