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

from ..core.changes import AddRoad, MoveDistrict, MovePeople, RemoveRoad, SetLanes, SetSpeed, Change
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


DISTRICT_M = 2000.0


def districts(city: City, size_m: float = DISTRICT_M, min_zones: int = 5) -> dict[str, list]:
    """Group internal zones into districts: square blocks `size_m` wide, small blocks merged into the
    nearest big one. Names are the largest zone's name, so they are stable between runs."""
    zs = [z for z in city.zones.values() if z.kind == "internal"]
    cells: dict = {}
    for z in zs:
        cells.setdefault((int(z.x // size_m), int(z.y // size_m)), []).append(z)
    big = {k: v for k, v in cells.items() if len(v) >= min_zones}
    if not big:
        big = cells
    for k, v in cells.items():
        if k not in big:
            near = min(big, key=lambda b: (b[0] - k[0]) ** 2 + (b[1] - k[1]) ** 2)
            big[near] = big[near] + v
    out = {}
    for k, v in big.items():
        lead = max(v, key=lambda z: (z.population + z.jobs, -z.id))
        out[lead.name.split(" (")[0]] = v
    return out


@register("move", "district")
class DistrictMove(Move):
    """Move 3-12% of a district's homes or jobs to another district, spread over the zones in each."""
    scale = "suburb"
    SHARES = (0.03, 0.06, 0.12)

    def __init__(self, jobs_prob=0.3):
        self.jobs_prob = jobs_prob
        self._cache = None

    def _districts(self, city):
        key = (id(city), len(city.zones))
        if not self._cache or self._cache[0] != key:
            self._cache = (key, districts(city))
        return self._cache[1]

    def propose(self, city, rng):
        ds = self._districts(city)
        names = sorted(ds)
        what = "jobs" if rng.random() < self.jobs_prob else "population"
        a, b = rng.choice(len(names), 2, replace=False)
        return self.build(city, ds, names[a], names[b], what, float(rng.choice(self.SHARES)))

    def build(self, city, ds, sn, dn, what, share):
        """The MoveDistrict that shifts `share` of district `sn`'s homes or jobs to district `dn`, or None."""
        src = [z for z in ds[sn] if not z.protected and z.land_use != "green"]
        dst = [z for z in ds[dn] if not z.protected and z.land_use != "green"]
        tot = sum(getattr(z, what) for z in src)
        if not src or not dst or tot < 100:
            return None
        if what == "population":
            room = {z.id: max(z.max_density_pph * z.area_m2 / 10_000 - z.population, 0) for z in dst}
        else:
            room = {z.id: (max(z.max_jobs - z.jobs, 0) if z.max_jobs is not None else 1e9) for z in dst}
        want = min(tot * share, sum(room.values()))
        if want < 50:
            return None
        take = {z.id: getattr(z, what) / tot * want for z in src}
        rsum = sum(room.values())
        give = {z.id: min(room[z.id], want * room[z.id] / rsum) for z in dst}
        gtot = sum(give.values())
        if gtot < 50:
            return None
        transfers, i = [], 0
        si = sorted(take)
        for d in sorted(give):                       # pair up sources and destinations proportionally
            need = give[d]
            while need > 0.5 and i < len(si):
                x = min(take[si[i]], need)
                if x >= 1:
                    transfers.append((si[i], d, round(x)))
                take[si[i]] -= x
                need -= x
                if take[si[i]] < 0.5:
                    i += 1
        transfers = [t for t in transfers if t[2] >= 1]
        if not transfers:
            return None
        return MoveDistrict(src_name=sn, dst_name=dn, what=what, transfers=transfers)


# ---------------------------------------------------------------------------------------------
# Guided moves. Random proposals almost never repeat between seeds: a run tries only ~100 edits out
# of thousands of possible job moves and new roads, so two seeds rarely pick the same ones. Guided
# moves rank every candidate with a cheap estimate (no traffic model) and pick from the top few,
# so seeds are drawn to the same promising changes. The real score still decides what is kept.
# ---------------------------------------------------------------------------------------------
def _pick_ranked(ranked, rng, top=8):
    """Pick one of the best `top` candidates, the best most often."""
    top = ranked[:top]
    if not top:
        return None
    w = 1.0 / (np.arange(len(top)) + 1.0) ** 2
    return top[rng.choice(len(top), p=w / w.sum())]


class _StaticProxy:
    """Cheap score of a transfer of homes or jobs, from the metrics that need no traffic run
    (density, jobs-and-homes balance, sprawl, density and job-capacity limits). Weights and
    scale come from the optimiser's objective."""

    def __init__(self, city, objective):
        self.zs = [z for z in city.zones.values() if z.kind != "external"]
        self.idx = {z.id: i for i, z in enumerate(self.zs)}
        xy = np.array([[z.x, z.y] for z in self.zs])
        self.xy = xy
        rad = getattr(objective.metrics.get("balance"), "radius", 2000.0)
        d = np.hypot(xy[:, None, 0] - xy[None, :, 0], xy[:, None, 1] - xy[None, :, 1])
        self.near = (d <= rad).astype(np.float32)
        self.area_ha = np.array([max(z.area_m2 / 10_000, 1e-9) for z in self.zs])
        self.cap_pop = np.array([z.max_density_pph * z.area_m2 / 10_000 for z in self.zs])
        self.cap_jobs = np.array([z.max_jobs if z.max_jobs is not None else np.inf for z in self.zs])
        self.w = objective.weights
        self.base = objective.baseline

    def _vals(self, pop, jobs):
        v = {}
        if "compactness" in self.w:
            v["compactness"] = float(np.dot(pop, pop / self.area_ha) / max(pop.sum(), 1))
        if "balance" in self.w:
            J, P = self.near @ jobs, self.near @ pop
            ratio = jobs.sum() / max(pop.sum(), 1)
            mism = np.abs(J - ratio * P) / np.maximum(J + ratio * P, 1.0)
            v["balance"] = float(np.dot(mism, pop) / max(pop.sum(), 1) * 100)
        if "sprawl" in self.w:
            cx, cy = (self.xy * jobs[:, None]).sum(0) / max(jobs.sum(), 1)
            dist = np.hypot(self.xy[:, 0] - cx, self.xy[:, 1] - cy) / 1000
            v["sprawl"] = float(np.dot(dist, pop) / max(pop.sum(), 1))
        if "overcrowding" in self.w:
            v["overcrowding"] = float(np.maximum(pop - self.cap_pop, 0).sum())
        if "jobs_over_capacity" in self.w:
            v["jobs_over_capacity"] = float(np.maximum(jobs - self.cap_jobs, 0).sum())
        return v

    def state(self):
        return (np.array([z.population for z in self.zs], float), np.array([z.jobs for z in self.zs], float))

    def gain(self, pop, jobs, cur, ch):
        """Estimated score change (negative = better) if `ch` were applied; `cur` = self._vals(pop, jobs)."""
        p, j = pop.copy(), jobs.copy()
        tgt = p if ch.what == "population" else j
        for s, d, a in ch.transfers:
            tgt[self.idx[s]] -= a
            tgt[self.idx[d]] += a
        new = self._vals(p, j)
        total = 0.0
        for n, v in new.items():
            b = self.base.get(n, cur[n])
            denom = abs(b) if abs(b) > 1e-9 else {"overcrowding": 1000.0, "jobs_over_capacity": 1000.0}.get(n, 1.0)
            pct = (v - cur[n]) / denom * 100
            hi = n in ("compactness",)
            total += self.w[n] * (-pct if hi else pct)
        return total


@register("move", "guided_district")
class GuidedDistrictMove(DistrictMove):
    """District moves of homes and jobs, picked from the best few by the cheap estimate.

    Jobs and homes are both ranked, then a pick is made from the best few of each kind."""
    def __init__(self, jobs_prob=0.45, shares=(0.03, 0.06, 0.12)):
        super().__init__(jobs_prob)
        self.shares = shares
        self.objective = None
        self._proxy = None
        self._ranked = None

    def bind(self, objective):
        self.objective = objective

    def _rank(self, city):
        if self._proxy is None:
            self._proxy = _StaticProxy(city, self.objective)
        px = self._proxy
        pop, jobs = px.state()
        key = hash((pop.tobytes(), jobs.tobytes()))
        if self._ranked and self._ranked[0] == key:
            return self._ranked[1]
        cur = px._vals(pop, jobs)
        ds = self._districts(city)
        names = sorted(ds)
        out = {"population": [], "jobs": []}
        for what in out:
            for sn in names:
                for dn in names:
                    if sn == dn:
                        continue
                    for sh in self.shares:
                        ch = self.build(city, ds, sn, dn, what, sh)
                        if ch is not None:
                            out[what].append((px.gain(pop, jobs, cur, ch), ch))
            out[what].sort(key=lambda t: t[0])
        self._ranked = (key, out)
        return out

    def propose(self, city, rng):
        if self.objective is None:
            return super().propose(city, rng)
        ranked = self._rank(city)
        what = "jobs" if rng.random() < self.jobs_prob else "population"
        pick = _pick_ranked(ranked[what], rng)
        return pick[1] if pick else None


class _GuidedRoad(Move):
    """Candidate new roads ranked by metres of detour saved, weighted by how busy the two ends are."""
    kind = "local"
    min_m, max_m, detour_ratio = 120, 700, 2.5
    busy_only = False

    def __init__(self):
        self._ranked = None
        self._tried: set = set()

    def _candidates(self, city):
        net = city.network
        key = (id(city), net.version)
        if self._ranked and self._ranked[0] == key:
            return self._ranked[1]
        from scipy.spatial import cKDTree
        busy = {"arterial", "collector", "trunk"}
        if self.busy_only:
            ends = {n for r in net.roads.values() if r.kind in busy and r.drive for n in (r.u, r.v)}
        else:
            ends = set(net.nodes)
        nodes = [net.nodes[i] for i in sorted(ends) if net.nodes[i].kind == "junction"]
        zs = [z for z in city.zones.values() if z.kind == "internal"]
        tree = cKDTree(np.array([[z.x, z.y] for z in zs]))
        act = np.array([z.population + z.jobs for z in zs], float)
        cn = net.compile()
        xy = np.array([[n.x, n.y] for n in nodes])
        ntree = cKDTree(xy)
        _, zi = tree.query(xy)
        w = np.sqrt(act[zi] + 1.0)
        cand = []
        for ai, a in enumerate(nodes):
            near = [bi for bi in ntree.query_ball_point(xy[ai], self.max_m) if bi > ai]
            near = [bi for bi in near if np.hypot(*(xy[bi] - xy[ai])) >= self.min_m]
            if not near:
                continue
            d, *_ = cn.shortest(cn.length, [cn.node_index[a.id]], mask=cn.drive_ok)
            for bi in near:
                b = nodes[bi]
                straight = float(np.hypot(*(xy[bi] - xy[ai])))
                net_d = d[0, cn.node_index[b.id]]
                if np.isfinite(net_d) and net_d < straight * self.detour_ratio:
                    continue
                saved = (net_d if np.isfinite(net_d) else straight * 6) - straight
                cand.append((-(saved * w[ai] * w[bi]), a, b))
        cand.sort(key=lambda t: t[0])
        self._ranked = (key, cand)
        self._tried = set()
        return cand

    def propose(self, city, rng):
        ok = []
        for c in self._candidates(city):       # first few untried ones that do not cross a river or rail line
            if (c[1].id, c[2].id) in self._tried:
                continue
            if not _crosses_barrier(city, c[1], c[2]):
                ok.append(c)
            if len(ok) >= 8:
                break
        pick = _pick_ranked(ok, rng)
        if pick:
            self._tried.add((pick[1].id, pick[2].id))   # work down the list rather than retry the same road
        return AddRoad(u=pick[1].id, v=pick[2].id, kind=self.kind) if pick else None


@register("move", "guided_link")
class GuidedLinkMove(_GuidedRoad):
    """Missing local link: the worst-connected nearby pair of busy places."""


@register("move", "guided_arterial")
class GuidedArterialMove(_GuidedRoad):
    """New arterial road, 1-4 km long, where the trip between the ends is a long detour today."""
    kind, min_m, max_m, detour_ratio, busy_only = "arterial", 1000, 4000, 1.8, True
