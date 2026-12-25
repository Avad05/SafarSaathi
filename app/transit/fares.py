"""What a trip costs by train and metro, from the fares in the timetables.

One train ticket covers a change to another train, and one metro ticket a change within the same
operator. The bus timetable has no fares.
"""

import csv
import io
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property
from itertools import groupby
from pathlib import Path

from app.transit.metro import metro
from app.transit.otp import Ride

RAIL_CLASSES = {"sj_second": "second", "sj_first": "first", "sj_ac_emu": "ac"}


@dataclass(frozen=True)
class Ticket:
    kind: str  # train or metro
    price: int  # rupees: second class, or for an AC local if they take one
    first_class: int | None = None
    ac: bool = False
    ordinary: int | None = None  # second class, when `price` is for an AC local


class Fares:
    def __init__(self, raw: Path = Path("data/raw")):
        self._raw = raw

    def reload(self) -> None:
        """Read the newest fares the next time they are needed."""
        for name in ("_rail", "_metro"):
            self.__dict__.pop(name, None)

    def _tables(self, feed: str, *names: str) -> list[list[dict]] | None:
        files = list(self._raw.glob(f"*/{feed}/{feed}.gtfs.zip"))
        if not files:
            return None
        with zipfile.ZipFile(max(files)) as z:
            if any(f"{name}.txt" not in z.namelist() for name in names):
                return None
            return [
                list(csv.DictReader(io.TextIOWrapper(z.open(f"{name}.txt"), "utf-8-sig")))
                for name in names
            ]

    @cached_property
    def _rail(self) -> dict[tuple[str, str], dict[str, int]]:
        """Two stations -> the price of each class."""
        tables = self._tables("rail", "fare_products", "stop_areas", "fare_leg_rules")
        if not tables:
            return {}
        products, areas, rules = tables
        price = {p["fare_product_id"]: round(float(p["amount"])) for p in products}
        stop = {a["area_id"]: a["stop_id"] for a in areas}
        found: dict[tuple[str, str], dict[str, int]] = {}
        for rule in rules:
            product = rule["fare_product_id"]
            kind = RAIL_CLASSES.get(product.rpartition("_")[0])
            ends = stop.get(rule["from_area_id"]), stop.get(rule["to_area_id"])
            if kind and all(ends):
                found.setdefault(ends, {})[kind] = price[product]
        return found

    @cached_property
    def _metro(self) -> tuple[dict[str, str], dict[tuple[str, str, str], int]]:
        """Stop -> its fare zone, and an operator and two zones -> the price."""
        tables = self._tables("metro", "stops", "fare_attributes", "fare_rules")
        if not tables:
            return {}, {}
        stops, prices, rules = tables
        fare = {p["fare_id"]: (p["agency_id"], round(float(p["price"]))) for p in prices}
        between = {}
        for rule in rules:
            operator, price = fare[rule["fare_id"]]
            between[operator, rule["origin_id"], rule["destination_id"]] = price
        return {s["stop_id"]: s["zone_id"] for s in stops}, between

    def tickets(self, rides: Iterable[Ride]) -> list[Ticket]:
        """What they have to buy, in order. Nothing if we don't know the price of all of it."""
        parts = [bought for _, bought in self._parts(rides)]
        return [ticket for bought in parts for ticket in bought] if all(parts) else []

    def _parts(self, rides: Iterable[Ride]) -> list[tuple[list[Ride], list[Ticket]]]:
        """The rides with one operator, and the tickets for them if we know the price."""
        found = []
        for operator, group in groupby(rides, key=_operator):
            same = list(group)
            if operator == "rail":
                bought = [self._train(same)]
            else:
                whole = self._by_metro(operator, same[0], same[-1])
                bought = [whole] if whole else [self._by_metro(operator, r, r) for r in same]
            found.append((same, bought if all(bought) else []))
        return found

    def to_buy(self, rides: Iterable[Ride]) -> list[str]:
        """Short enough for a button: "train.s10.f60" is a train ticket for 10 rupees in second
        class or 60 in first, and "2A/7.m30" one for metro lines 2A and 7."""
        found = []
        for same, bought in self._parts(rides):
            train = same[0].stop.startswith("rail:")
            lines = dict.fromkeys(ride.line[0] for ride in same if ride.line[0])
            name = "train" if train else "/".join(lines)
            if not name:
                continue
            if not train:
                prices = {"m": sum(ticket.price for ticket in bought)}
            elif bought:
                [ticket] = bought
                usual = {"s": ticket.price, "f": ticket.first_class}
                prices = {"a": ticket.price, "s": ticket.ordinary} if ticket.ac else usual
            else:
                prices = {}
            found.append(".".join([name, *(f"{kind}{p}" for kind, p in prices.items() if p)]))
        return found

    def _train(self, rides: list[Ride]) -> Ticket | None:
        ends = _stop(rides[0].stop), _stop(rides[-1].get_off)
        prices = self._rail.get(ends, {})
        if any("AC local" in (ride.line[1] or "") for ride in rides):
            if "ac" not in prices:
                return None
            return Ticket("train", prices["ac"], ac=True, ordinary=prices.get("second"))
        if "second" not in prices:
            return None
        return Ticket("train", prices["second"], prices.get("first"))

    def _by_metro(self, operator: str | None, first: Ride, last: Ride) -> Ticket | None:
        zones, between = self._metro
        ends = zones.get(_stop(first.stop)), zones.get(_stop(last.get_off))
        price = between.get((operator, *ends))
        return Ticket("metro", price) if price else None


def _stop(stop_id: str) -> str:
    return stop_id.partition(":")[2]


def _operator(ride: Ride) -> str | None:
    if ride.stop.startswith("rail:"):
        return "rail"
    return dict(metro.routes.values()).get(ride.line[0])


fares = Fares()
