"""Edits to a city, as undoable objects.

Everything that changes a city (an optimiser move, a planner's manual edit, a
roadworks event) is a `Change`. Each change can be applied, reverted, priced and
described in plain English, which is what makes results explainable: the
optimiser's output is a list of changes with reasons, not a black-box map.

To add a new kind of edit, subclass `Change` and register it with
`@register("change", "your_name")`.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from .city import City
from .network import Road
from .registry import register

# Indicative NZD capital costs (2026). Override in config.
COSTS = {
    "lane_km_new": 6_000_000,      # widening an urban road, per lane-km
    "road_km_new_local": 4_000_000,
    "road_km_new_collector": 7_000_000,
    "road_km_new_arterial": 12_000_000,
    "lane_km_remove": 400_000,     # reallocating a lane (kerbs, marking, signals)
    "speed_change_per_km": 20_000,
    "rezone_per_ha": 50_000,
}


@dataclass
class Change:
    reason: str = ""
    # True if this change can be undone in any order relative to other commuting
    # changes on the same target (e.g. adding/removing residents is additive).
    commutes = False

    def apply(self, city: City): ...
    def revert(self, city: City): ...
    def cost_nzd(self, city: City) -> float:
        return 0.0
    def describe(self, city: City) -> str:
        return type(self).__name__
    def targets(self) -> dict:
        """What this change touches, for highlighting in the UI."""
        return {}


@register("change", "set_lanes")
@dataclass
class SetLanes(Change):
    road_id: int = -1
    lanes: int = 1
    _old: dict = field(default_factory=dict, repr=False)

    def apply(self, city):
        self._old = city.network.update_road(self.road_id, lanes=self.lanes)
    def revert(self, city):
        city.network.update_road(self.road_id, **self._old)
    def cost_nzd(self, city):
        r = city.network.roads[self.road_id]
        old = self._old.get("lanes", r.lanes)
        dirs = 1 if r.oneway else 2
        delta = (self.lanes - old) * dirs * r.length_m / 1000
        return delta * COSTS["lane_km_new"] if delta > 0 else -delta * COSTS["lane_km_remove"]
    def describe(self, city):
        r = city.network.roads[self.road_id]
        old = self._old.get("lanes", "?")
        return f"{_name(r)}: {old} → {self.lanes} lanes each way"
    def targets(self):
        return {"roads": [self.road_id]}


@register("change", "set_speed")
@dataclass
class SetSpeed(Change):
    road_id: int = -1
    speed_kph: float = 50
    _old: dict = field(default_factory=dict, repr=False)

    def apply(self, city):
        self._old = city.network.update_road(self.road_id, speed_kph=self.speed_kph)
    def revert(self, city):
        city.network.update_road(self.road_id, **self._old)
    def cost_nzd(self, city):
        return city.network.roads[self.road_id].length_m / 1000 * COSTS["speed_change_per_km"]
    def describe(self, city):
        r = city.network.roads[self.road_id]
        return f"{_name(r)}: speed limit {self._old.get('speed_kph', '?'):.0f} → {self.speed_kph:.0f} km/h"
    def targets(self):
        return {"roads": [self.road_id]}


@register("change", "add_road")
@dataclass
class AddRoad(Change):
    u: int = -1
    v: int = -1
    kind: str = "local"
    road_id: int | None = None

    def apply(self, city):
        r = city.network.add_road(self.u, self.v, id=self.road_id, kind=self.kind, name="New link")
        self.road_id = r.id
    def revert(self, city):
        city.network.remove_road(self.road_id)
    def cost_nzd(self, city):
        n = city.network.nodes
        import math
        km = math.hypot(n[self.u].x - n[self.v].x, n[self.u].y - n[self.v].y) / 1000
        return km * COSTS.get(f"road_km_new_{self.kind}", COSTS["road_km_new_local"])
    def describe(self, city):
        return f"New {self.kind} road joining nodes {self.u} and {self.v}"
    def targets(self):
        return {"roads": [self.road_id] if self.road_id is not None else [], "nodes": [self.u, self.v]}


@register("change", "remove_road")
@dataclass
class RemoveRoad(Change):
    road_id: int = -1
    _saved: Road | None = field(default=None, repr=False)

    def apply(self, city):
        self._saved = city.network.remove_road(self.road_id)
    def revert(self, city):
        city.network.restore_road(self._saved)
    def cost_nzd(self, city):
        r = self._saved or city.network.roads.get(self.road_id)
        return r.length_m / 1000 * COSTS["lane_km_remove"] if r else 0.0
    def describe(self, city):
        r = self._saved or city.network.roads.get(self.road_id)
        return f"Close {_name(r)} to traffic" if r else f"Close road {self.road_id}"
    def targets(self):
        return {"roads": [self.road_id]}


@register("change", "move_people")
@dataclass
class MovePeople(Change):
    """Shift residents or jobs between zones: the suburb-scale lever."""
    commutes = True
    src: int = -1
    dst: int = -1
    amount: float = 0.0
    what: str = "population"   # population | jobs

    def apply(self, city):
        city.zones[self.src].__dict__[self.what] -= self.amount
        city.zones[self.dst].__dict__[self.what] += self.amount
        city.touch_zones()
    def revert(self, city):
        city.zones[self.src].__dict__[self.what] += self.amount
        city.zones[self.dst].__dict__[self.what] -= self.amount
        city.touch_zones()
    def cost_nzd(self, city):
        # rough: rezoning cost proportional to the destination area touched
        return COSTS["rezone_per_ha"] * min(city.zones[self.dst].area_m2 / 10_000, 50) * 0.1
    def describe(self, city):
        noun = "residents" if self.what == "population" else "jobs"
        return f"Plan for {self.amount:,.0f} {noun} in {city.zones[self.dst].name} instead of {city.zones[self.src].name}"
    def targets(self):
        return {"zones": [self.src, self.dst]}


@register("change", "move_district")
@dataclass
class MoveDistrict(Change):
    """Shift residents or jobs from one district to another, spread over the zones in each.

    A district is a block of neighbouring zones (see `districts`). One change moves many
    small amounts at once, so its effect is large compared with solver noise and the space of
    choices is small enough for different seeds to find the same ones.
    """
    commutes = True
    src_name: str = ""
    dst_name: str = ""
    what: str = "population"
    transfers: list = field(default_factory=list)    # [(src zone id, dst zone id, amount)]

    @property
    def amount(self):
        return sum(t[2] for t in self.transfers)

    def apply(self, city):
        for s, d, a in self.transfers:
            city.zones[s].__dict__[self.what] -= a
            city.zones[d].__dict__[self.what] += a
        city.touch_zones()
    def revert(self, city):
        for s, d, a in self.transfers:
            city.zones[s].__dict__[self.what] += a
            city.zones[d].__dict__[self.what] -= a
        city.touch_zones()
    def cost_nzd(self, city):
        return sum(COSTS["rezone_per_ha"] * min(city.zones[d].area_m2 / 10_000, 50) * 0.1 for _, d, _ in self.transfers)
    def describe(self, city):
        noun = "residents" if self.what == "population" else "jobs"
        return f"Plan for {self.amount:,.0f} {noun} in the {self.dst_name} district instead of the {self.src_name} district"
    def targets(self):
        return {"zones": sorted({t[0] for t in self.transfers} | {t[1] for t in self.transfers}),
                "districts": [self.src_name, self.dst_name]}


@register("change", "roadworks")
@dataclass
class Roadworks(Change):
    """Temporary capacity reduction. Used by the time simulator, not the optimiser."""
    road_id: int = -1
    capacity_factor: float = 0.5
    start_h: float = 0.0
    end_h: float = 24.0
    speed_kph: float | None = 30
    _old: dict = field(default_factory=dict, repr=False)

    def apply(self, city):
        ch = {"capacity_factor": self.capacity_factor}
        if self.speed_kph is not None:
            ch["speed_kph"] = min(self.speed_kph, city.network.roads[self.road_id].speed_kph)
        self._old = city.network.update_road(self.road_id, **ch)
    def revert(self, city):
        city.network.update_road(self.road_id, **self._old)
    def describe(self, city):
        r = city.network.roads[self.road_id]
        return (f"Roadworks on {_name(r)} {_hhmm(self.start_h)}–{_hhmm(self.end_h)}: "
                f"capacity {self.capacity_factor:.0%}")
    def targets(self):
        return {"roads": [self.road_id]}


def _name(r: Road | None) -> str:
    if r is None:
        return "road"
    return r.name or f"{r.kind} road #{r.id}"


def _hhmm(h: float) -> str:
    return f"{int(h) % 24:02d}:{int(round((h % 1) * 60)):02d}"


@dataclass
class Scenario:
    """A named, ordered list of changes on top of a base city."""
    name: str
    changes: list[Change] = field(default_factory=list)

    def apply_all(self, base: City) -> City:
        city = copy.deepcopy(base)
        for ch in self.changes:
            ch.apply(city)
        return city

    def total_cost(self, city: City) -> float:
        return sum(c.cost_nzd(city) for c in self.changes)
