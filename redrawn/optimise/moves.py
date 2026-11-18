"""Moves: the kinds of edit an optimiser is allowed to try.

Road scale:   change lanes, change speed limit, add a missing link, close a road.
Suburb scale: move planned residents or jobs between zones.

Each move proposes one `Change` (or None if it cannot find a valid one). Moves
never touch anything marked `protected`.
"""
from __future__ import annotations

import math

import numpy as np
from scipy.sparse.csgraph import connected_components

from ..core.changes import AddRoad, MovePeople, RemoveRoad, SetLanes, SetSpeed, Change
from ..core.city import City
from ..core.registry import register


class Move:
    scale = "road"
    def propose(self, city: City, rng: np.random.Generator) -> Change | None:
        raise NotImplementedError


def _editable_roads(city: City):
    return [r for r in city.network.roads.values()
            if not r.protected and r.kind not in ("connector", "path") and r.drive]


@register("move", "lanes")
class LanesMove(Move):
    def __init__(self, min_lanes=1, max_lanes=3):
        self.min_lanes, self.max_lanes = min_lanes, max_lanes

    def propose(self, city, rng):
        roads = _editable_roads(city)
        if not roads:
            return None
        r = roads[rng.integers(len(roads))]
        new = r.lanes + (1 if rng.random() < 0.5 else -1)
        if not self.min_lanes <= new <= self.max_lanes:
            return None
        return SetLanes(road_id=r.id, lanes=new)


@register("move", "speed")
class SpeedMove(Move):
    LIMITS = (30, 40, 50, 60, 80)
    MAX_BY_CLASS = {"local": 50, "collector": 60, "arterial": 80}   # NZ urban practice

    def propose(self, city, rng):
        roads = [r for r in _editable_roads(city) if r.kind in self.MAX_BY_CLASS]
        if not roads:
            return None
        r = roads[rng.integers(len(roads))]
        cap = self.MAX_BY_CLASS[r.kind]
        opts = [s for s in self.LIMITS if s != r.speed_kph and abs(s - r.speed_kph) <= 20 and s <= cap]
        return SetSpeed(road_id=r.id, speed_kph=float(rng.choice(opts))) if opts else None


@register("move", "new_link")
class NewLinkMove(Move):
    """Join two nearby junctions that are far apart by road (a missing link)."""
    def __init__(self, min_m=120, max_m=700, detour_ratio=2.5):
        self.min_m, self.max_m, self.ratio = min_m, max_m, detour_ratio

    def propose(self, city, rng):
        net = city.network
        junc = [n for n in net.nodes.values() if n.kind == "junction"]
        if len(junc) < 2:
            return None
        a = junc[rng.integers(len(junc))]
        near = [b for b in junc if b.id != a.id and self.min_m <= math.hypot(a.x - b.x, a.y - b.y) <= self.max_m]
        if not near:
            return None
        b = near[rng.integers(len(near))]
        if _crosses_barrier(city, a, b):
            return None
        straight = math.hypot(a.x - b.x, a.y - b.y)
        cn = net.compile()
        d, *_ = cn.shortest(cn.length, [cn.node_index[a.id]], mask=cn.drive_ok, limit=straight * self.ratio)
        if np.isfinite(d[0, cn.node_index[b.id]]):
            return None   # already well connected
        return AddRoad(u=a.id, v=b.id, kind="local")


_BARRIER_CACHE: dict = {}


@register("move", "new_arterial")
class NewArterialMove(Move):
    """A bold link: a new arterial road 1-4 km long between two busy-road junctions.

    Only proposed where the trip between the ends is a long detour by road
    today, and never across a river or lake.
    """
    def __init__(self, min_m=1000, max_m=4000, detour_ratio=1.8):
        self.min_m, self.max_m, self.ratio = min_m, max_m, detour_ratio

    def propose(self, city, rng):
        net = city.network
        busy = {"arterial", "collector", "trunk"}
        ends = set()
        for r in net.roads.values():
            if r.kind in busy and r.drive:
                ends.update((r.u, r.v))
        junc = [net.nodes[i] for i in sorted(ends) if net.nodes[i].kind == "junction"]
        if len(junc) < 2:
            return None
        a = junc[rng.integers(len(junc))]
        near = [b for b in junc if b.id != a.id and self.min_m <= math.hypot(a.x - b.x, a.y - b.y) <= self.max_m]
        if not near:
            return None
        b = near[rng.integers(len(near))]
        if _crosses_barrier(city, a, b):
            return None
        straight = math.hypot(a.x - b.x, a.y - b.y)
        cn = net.compile()
        d, *_ = cn.shortest(cn.length, [cn.node_index[a.id]], mask=cn.drive_ok, limit=straight * self.ratio)
        if np.isfinite(d[0, cn.node_index[b.id]]):
            return None
        return AddRoad(u=a.id, v=b.id, kind="arterial")


def _crosses_barrier(city, a, b) -> bool:
    """True if a new road a-b would cross a barrier (river, rail) given in city.meta."""
    segs = city.meta.get("barriers", [])
    if not segs:
        return False
    key = id(segs)
    if _BARRIER_CACHE.get("key") != key:
        from shapely.geometry import MultiLineString
        from shapely.prepared import prep
        _BARRIER_CACHE.update(key=key, geom=prep(MultiLineString([[tuple(p) for p in s] for s in segs if len(s) > 1])))
    from shapely.geometry import LineString
    return bool(_BARRIER_CACHE["geom"].intersects(LineString([(a.x, a.y), (b.x, b.y)])))


def _segments_cross(p1, p2, p3, p4) -> bool:
    def o(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return (o(p1, p2, p3) * o(p1, p2, p4) < 0) and (o(p3, p4, p1) * o(p3, p4, p2) < 0)


@register("move", "close_road")
class CloseRoadMove(Move):
    """Close a local road to cars, only if every zone can still reach every other."""
    def propose(self, city, rng):
        roads = [r for r in _editable_roads(city) if r.kind == "local"]
        if not roads:
            return None
        r = roads[rng.integers(len(roads))]
        saved = city.network.remove_road(r.id)
        try:
            ok = _zones_connected(city)
        finally:
            city.network.restore_road(saved)
        return RemoveRoad(road_id=r.id) if ok else None


def _zones_connected(city) -> bool:
    """Every zone can drive to every other zone."""
    cn = city.network.compile()
    zs = [z.centroid_node for z in city.zones.values() if z.centroid_node is not None]
    src = [cn.node_index[c] for c in zs]
    dst = [cn.sink_index[c] for c in zs]
    d, *_ = cn.shortest(cn.length, src, mask=cn.drive_ok)
    return bool(np.isfinite(d[:, dst]).all())


@register("move", "move_people")
class MovePeopleMove(Move):
    scale = "suburb"

    def __init__(self, share=0.05, max_amount=800, jobs_prob=0.3):
        self.share, self.max_amount, self.jobs_prob = share, max_amount, jobs_prob

    def propose(self, city, rng):
        zs = [z for z in city.zones.values() if not z.protected and z.land_use not in ("green",)]
        if len(zs) < 2:
            return None
        what = "jobs" if rng.random() < self.jobs_prob else "population"
        src = [z for z in zs if getattr(z, what) > 50]
        if not src:
            return None
        s = src[rng.integers(len(src))]
        d = zs[rng.integers(len(zs))]
        if d.id == s.id:
            return None
        amt = float(min(getattr(s, what) * self.share, self.max_amount))
        if what == "population":
            room = d.max_density_pph * d.area_m2 / 10_000 - d.population
            amt = min(amt, max(room, 0))
        elif d.max_jobs is not None:
            amt = min(amt, max(d.max_jobs - d.jobs, 0))
        if amt < 10:
            return None
        return MovePeople(src=s.id, dst=d.id, amount=round(amt), what=what)


@register("move", "relocate")
class RelocateMove(MovePeopleMove):
    """A bold suburb move: shift a large share (25-50%) of a zone's homes or jobs to a zone elsewhere."""
    def __init__(self):
        super().__init__(share=0.4, max_amount=5000, jobs_prob=0.3)

    def propose(self, city, rng):
        self.share = float(rng.uniform(0.25, 0.5))
        return super().propose(city, rng)
