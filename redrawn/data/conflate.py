"""Bring OpenStreetMap detail onto another road network (here, the council's).

The council network has the authoritative road classes and speed limits, but no
lane counts or intersection types. OpenStreetMap has both for much of the city.
This module matches the two geometrically and copies across:

  lanes        per-direction lane count, only where OSM records one
  roundabouts  junctions inside an OSM roundabout get control="roundabout"
  signals      OSM traffic signals at junctions the council list does not cover
               (mostly state highway signals run by NZTA, outside council records)

Matching a council segment to an OSM way: sample points at 20 / 50 / 80 % along
the segment; at each, find OSM drivable ways within `max_m` whose direction is
within 25 degrees; the way that wins at least two of the three samples is the
match. Untagged OSM ways do not change anything.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

import numpy as np

from ..core.city import City

DRIVABLE = {"motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link", "secondary",
            "secondary_link", "tertiary", "tertiary_link", "residential", "unclassified", "living_street"}


def _project(data: dict) -> dict[int, tuple[float, float]]:
    from pyproj import Transformer
    tr = Transformer.from_crs("EPSG:4326", "EPSG:2193", always_xy=True)
    nodes = [e for e in data["elements"] if e["type"] == "node"]
    X, Y = tr.transform(np.array([n["lon"] for n in nodes]), np.array([n["lat"] for n in nodes]))
    return {n["id"]: (float(x), float(y)) for n, x, y in zip(nodes, X, Y)}


def osm_lanes_per_direction(tags: dict) -> int | None:
    """Per-direction lanes from OSM tags, or None if OSM does not say."""
    oneway = tags.get("oneway") in ("yes", "1", "true", "-1") or tags.get("junction") == "roundabout" \
        or tags.get("highway") in ("motorway", "motorway_link")

    def num(k):
        try:
            return int(float(str(tags[k]).split(";")[0]))
        except (KeyError, ValueError):
            return None
    f, b = num("lanes:forward"), num("lanes:backward")
    if oneway:
        n = f or num("lanes")
        return max(n, 1) if n else None
    if f and b:
        return max(math.ceil((f + b) / 2), 1)
    total = num("lanes")
    if not total:
        return None
    total -= num("lanes:both_ways") or 0      # shared centre turning lane
    return max(total // 2, 1)


def _bearing(a, b) -> float:
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180.0


def _heading(a, b) -> float:
    """Direction of travel from a to b, degrees 0-360."""
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 360.0


def _along(geom: list, frac: float):
    """Point and local direction at a fraction of a polyline's length."""
    seg = [math.dist(p, q) for p, q in zip(geom[:-1], geom[1:])]
    target = sum(seg) * frac
    for (p, q), L in zip(zip(geom[:-1], geom[1:]), seg):
        if target <= L and L > 0:
            t = target / L
            return (p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])), _bearing(p, q)
        target -= L
    return tuple(geom[-1]), _bearing(geom[-2], geom[-1])


def match_ways(city: City, data: dict, xy=None, max_m: float = 15.0, max_angle: float = 25.0) -> dict[int, dict]:
    """road id -> tags of the matched OSM way."""
    from shapely import STRtree, LineString, Point
    xy = xy or _project(data)
    ways = [w for w in data["elements"] if w["type"] == "way" and w.get("tags", {}).get("highway") in DRIVABLE]
    lines, keep = [], []
    for w in ways:
        pts = [xy[n] for n in w["nodes"] if n in xy]
        if len(pts) >= 2:
            lines.append(LineString(pts)); keep.append(w)
    tree = STRtree(lines)
    out = {}
    for r in city.network.roads.values():
        if r.kind in ("connector", "path") or not r.geom or len(r.geom) < 2:
            continue
        votes = Counter()
        for frac in (0.2, 0.5, 0.8):
            (px, py), br = _along(r.geom, frac)
            p = Point(px, py)
            best, bd = None, max_m
            for k in tree.query(p.buffer(max_m)):
                d = lines[k].distance(p)
                if d > bd:
                    continue
                s = lines[k].project(p)
                a = lines[k].interpolate(max(s - 5, 0)); b = lines[k].interpolate(min(s + 5, lines[k].length))
                diff = abs(_bearing((a.x, a.y), (b.x, b.y)) - br) % 180
                if min(diff, 180 - diff) <= max_angle:
                    best, bd = int(k), d
            if best is not None:
                votes[best] += 1
        if votes:
            k, n = votes.most_common(1)[0]
            if n >= 2:
                out[r.id] = keep[k]["tags"]
    return out


def apply_lanes(city: City, matches: dict[int, dict]) -> dict:
    """Set per-direction lanes where the matched OSM way records them."""
    changed, confirmed, tagged = Counter(), 0, 0
    for rid, tags in matches.items():
        n = osm_lanes_per_direction(tags)
        if n is None:
            continue
        r = city.network.roads[rid]
        tagged += 1
        n = min(n, 4)
        if n == r.lanes:
            confirmed += 1
        else:
            changed[(r.kind, r.lanes, n)] += 1
            r.lanes = n
            r.source = (r.source + ";" if r.source else "") + "lanes:osm"
    city.network.version += 1
    return {"matched": len(matches), "with_lanes": tagged, "confirmed": confirmed,
            "changed": {f"{k} {a}->{b}": v for (k, a, b), v in sorted(changed.items())}}


def osm_speed(tags: dict) -> float | None:
    """Posted limit in km/h from an OSM maxspeed tag ("100", "80 km/h", "NZ:urban" = 50)."""
    v = (tags.get("maxspeed") or "").strip().lower()
    if v in ("nz:urban", "nz:urban_zone"):
        return 50.0
    m = re.match(r"(\d+)", v)
    return float(m.group(1)) if m else None


def apply_speeds(city: City, matches: dict[int, dict], kinds=("motorway", "trunk")) -> dict:
    """Use OSM speed limits on state highways.

    The council file's state highway speeds are unreliable outside the city
    (the Waikato Expressway towards Tamahere is recorded as 50 km/h); NZTA's
    limits are well mapped in OpenStreetMap.
    """
    changed = Counter()
    for rid, tags in matches.items():
        r = city.network.roads[rid]
        s = osm_speed(tags)
        if r.kind not in kinds or s is None or s == r.speed_kph:
            continue
        changed[(r.kind, int(r.speed_kph), int(s))] += 1
        r.speed_kph = s
        r.source = (r.source + ";" if r.source else "") + "speed:osm"
    city.network.version += 1
    return {f"{k} {a}->{b}": v for (k, a, b), v in sorted(changed.items())}


def roundabouts(data: dict, xy=None) -> list[tuple[float, float, float]]:
    """(x, y, radius) for each OSM roundabout (connected junction=roundabout ways) and mini-roundabout."""
    xy = xy or _project(data)
    ways = [w for w in data["elements"] if w["type"] == "way"
            and w.get("tags", {}).get("junction") in ("roundabout", "circular")]
    parent = {}

    def find(a):
        while parent.setdefault(a, a) != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        return a
    for w in ways:
        for n in w["nodes"][1:]:
            parent[find(n)] = find(w["nodes"][0])
    groups = defaultdict(set)
    for w in ways:
        for n in w["nodes"]:
            if n in xy:
                groups[find(n)].add(n)
    out = []
    for nodes in groups.values():
        P = np.array([xy[n] for n in nodes])
        c = P.mean(axis=0)
        out.append((float(c[0]), float(c[1]), float(np.hypot(*(P - c).T).max())))
    for e in data["elements"]:
        if e["type"] == "node" and e.get("tags", {}).get("highway") == "mini_roundabout" and e["id"] in xy:
            out.append((*xy[e["id"]], 4.0))
    return out


def _junctions(city: City):
    deg = Counter()
    for r in city.network.roads.values():
        if r.kind != "connector":
            deg[r.u] += 1; deg[r.v] += 1
    return [n for n in city.network.nodes.values() if n.kind == "junction" and deg[n.id] >= 3]


def mark_roundabouts(city: City, rbs, delay_s: float = 6.0, margin_m: float = 15.0) -> int:
    """Junctions on or inside each roundabout get control="roundabout" (signals stay signals)."""
    cand = _junctions(city)
    xy = np.array([[n.x, n.y] for n in cand])
    hit = 0
    for x, y, rad in rbs:
        d = np.hypot(xy[:, 0] - x, xy[:, 1] - y)
        idx = np.where(d <= rad + margin_m)[0]
        if len(idx) == 0:
            continue
        for k in idx:
            n = cand[int(k)]
            if n.control != "signal":
                n.control, n.delay_s, n.group = "roundabout", delay_s, hit
        hit += 1
    city.network.version += 1
    return hit


def osm_signals(data: dict, xy=None, cluster_m: float = 40.0) -> list[tuple[float, float]]:
    """Intersection signals from OSM (pedestrian-only crossings left out), one point per cluster."""
    xy = xy or _project(data)
    pts = [xy[e["id"]] for e in data["elements"] if e["type"] == "node" and e["id"] in xy
           and e.get("tags", {}).get("highway") == "traffic_signals"
           and e.get("tags", {}).get("crossing") is None and e["tags"].get("traffic_signals") != "crossing"]
    out: list[list] = []
    for p in pts:
        for c in out:
            if math.dist(p, (c[0] / c[2], c[1] / c[2])) <= cluster_m:
                c[0] += p[0]; c[1] += p[1]; c[2] += 1
                break
        else:
            out.append([p[0], p[1], 1])
    return [(c[0] / c[2], c[1] / c[2]) for c in out]


def mark_extra_signals(city: City, pts, delay_s: float = 20.0, max_m: float = 40.0, skip_m: float = 80.0) -> int:
    """Mark OSM signals not already covered by a signalised junction."""
    cand = _junctions(city)
    xy = np.array([[n.x, n.y] for n in cand])
    sig = np.array([[n.x, n.y] for n in city.network.nodes.values() if n.control == "signal"] or [[1e12, 1e12]])
    hit = 0
    for x, y in pts:
        if np.hypot(sig[:, 0] - x, sig[:, 1] - y).min() <= skip_m:
            continue
        d = np.hypot(xy[:, 0] - x, xy[:, 1] - y)
        k = int(d.argmin())
        if d[k] <= max_m:
            cand[k].control, cand[k].delay_s = "signal", delay_s
            sig = np.vstack([sig, [[cand[k].x, cand[k].y]]])
            hit += 1
    city.network.version += 1
    return hit


def conflate_osm(city: City, data: dict) -> dict:
    """All of the above, in order. Returns a summary for city.meta."""
    xy = _project(data)
    matches = match_ways(city, data, xy)
    lanes = apply_lanes(city, matches)
    speeds = apply_speeds(city, matches)
    n_sig = mark_extra_signals(city, osm_signals(data, xy))
    rbs = roundabouts(data, xy)
    n_rb = mark_roundabouts(city, rbs)
    return {"lanes": lanes, "speeds": speeds, "extra_signals": n_sig, "roundabouts_osm": len(rbs), "roundabouts_marked": n_rb,
            "roundabout_junctions": sum(n.control == "roundabout" for n in city.network.nodes.values())}


# ------------------------------------------------------------ roads the base network lacks
# OSM class -> (model class, default lanes each way, per-lane capacity), matching hamilton.LANES
OSM_CLASS = {
    "motorway": ("motorway", 2, 1900), "motorway_link": ("motorway", 1, 1500),
    "trunk": ("trunk", 1, 1300), "trunk_link": ("trunk", 1, 1300),
    "primary": ("arterial", 1, 1000), "primary_link": ("arterial", 1, 1000),
    "secondary": ("arterial", 1, 1000), "secondary_link": ("arterial", 1, 1000),
    "tertiary": ("collector", 1, 800), "tertiary_link": ("collector", 1, 800),
    "residential": ("local", 1, 600), "unclassified": ("local", 1, 600), "living_street": ("local", 1, 600),
}
DEFAULT_SPEED = {"motorway": 110, "trunk": 80, "arterial": 50, "collector": 50, "local": 50}


def split_road(net, rid: int, x: float, y: float, min_end_m: float = 8.0) -> int:
    """Split a road at the point on it nearest (x, y). Returns the node there (an end if close)."""
    r = net.roads[rid]
    g = r.geom or [[net.nodes[r.u].x, net.nodes[r.v].y], [net.nodes[r.v].x, net.nodes[r.v].y]]
    best = None
    run = 0.0
    for k, (p, q) in enumerate(zip(g[:-1], g[1:])):
        L = math.dist(p, q)
        t = 0.0 if L == 0 else max(0.0, min(1.0, ((x - p[0]) * (q[0] - p[0]) + (y - p[1]) * (q[1] - p[1])) / L ** 2))
        px, py = p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])
        d = math.hypot(px - x, py - y)
        if best is None or d < best[0]:
            best = (d, k, px, py, run + t * L)
        run += L
    _, k, px, py, s = best
    total = run
    if s < min_end_m:
        return r.u
    if total - s < min_end_m:
        return r.v
    mid = net.add_node(px, py).id
    keep = {f: getattr(r, f) for f in ("kind", "lanes", "speed_kph", "oneway", "name", "drive", "walk", "protected",
                                        "cap_per_lane", "capacity_factor", "ff_speed_factor", "source")}
    net.remove_road(rid)
    g1 = [list(p) for p in g[:k + 1]] + [[px, py]]
    g2 = [[px, py]] + [list(p) for p in g[k + 1:]]
    net.add_road(r.u, mid, length_m=s, geom=g1, **keep)
    net.add_road(mid, r.v, length_m=total - s, geom=g2, **keep)
    return mid


def add_missing_roads(net, data: dict, area=None, xy=None, cover_m: float = 25.0, same_name_m: float = 50.0, attach_m: float = 30.0, link_m: float = 400.0,
                      pair_m: float = 60.0) -> dict:
    """Add OSM drivable roads that the network does not have (e.g. built after it was surveyed).

    A way is missing when less than half of points every 20 m along it lie within
    `cover_m` of an existing road. Missing ways are joined to the network only
    where OSM itself joins them (shared nodes), so bridges stay bridges. Each join
    snaps to an existing junction, or splits the existing road there.
    `area` (a prepared shapely geometry) limits additions to the modelled area.
    """
    from shapely import STRtree, LineString, Point
    xy = xy or _project(data)
    base = [r for r in net.roads.values() if r.kind != "connector"]
    lines = [LineString(r.geom if r.geom else [[net.nodes[r.u].x, net.nodes[r.u].y], [net.nodes[r.v].x, net.nodes[r.v].y]])
             for r in base]
    tree = STRtree(lines)
    ways = [w for w in data["elements"] if w["type"] == "way" and w.get("tags", {}).get("highway") in OSM_CLASS]
    missing, covered_at = [], defaultdict(set)
    for w in ways:
        pts = [xy[n] for n in w["nodes"] if n in xy]
        if len(pts) < 2:
            continue
        ln = LineString(pts)
        if area is not None and not area.intersects(ln):
            continue
        k = max(int(ln.length // 20), 2)
        name = w["tags"].get("name") or ""

        def local_bearing(line, pt):
            s = line.project(pt)
            a = line.interpolate(max(s - 5, 0)); b = line.interpolate(min(s + 5, line.length))
            return _bearing((a.x, a.y), (b.x, b.y))

        def covered(pt):
            # a parallel road close by, or the same-named road a little further (a centreline
            # between carriageways). Roads crossing on a bridge are not parallel, so do not count.
            br = local_bearing(ln, pt)
            for j in tree.query(pt, predicate="dwithin", distance=same_name_m):
                if lines[j].distance(pt) > cover_m and not (name and base[j].name == name):
                    continue
                diff = abs(local_bearing(lines[j], pt) - br) % 180
                if min(diff, 180 - diff) <= 35:
                    return True
            return False
        cov = np.mean([covered(ln.interpolate(i / k, normalized=True)) for i in range(k + 1)])
        if cov < 0.5:
            missing.append(w)
        else:
            for n in w["nodes"]:
                covered_at[n].add(w["tags"].get("name") or "")
    if not missing:
        return {"added_roads": 0, "added_km": 0.0}

    use = Counter()
    for w in missing:
        for i, n in enumerate(w["nodes"]):
            use[n] += 2 if i in (0, len(w["nodes"]) - 1) else 1
    split = {n for n, c in use.items() if c >= 2} | {n for w in missing for n in w["nodes"] if n in covered_at}
    node_of: dict[int, int] = {}
    attached = 0

    def attach(osm_id) -> int:
        nonlocal attached
        if osm_id in node_of:
            return node_of[osm_id]
        x, y = xy[osm_id]
        nid = None
        if osm_id in covered_at or use[osm_id] == 2:       # meets an existing road, or a dead end
            p = Point(x, y)
            names = covered_at.get(osm_id, set())
            cand = sorted(((lines[k].distance(p), base[k]) for k in tree.query(p, predicate="dwithin", distance=attach_m)),
                          key=lambda t: (not any(nm and nm == t[1].name for nm in names), t[0]))
            if cand and cand[0][1].id in net.roads:
                nid = split_road(net, cand[0][1].id, x, y)
                attached += 1
        if nid is None:
            nid = net.add_node(x, y).id
        node_of[osm_id] = nid
        return nid

    added, km = 0, 0.0
    for w in missing:
        t = w["tags"]
        kind, lanes0, cpl = OSM_CLASS[t["highway"]]
        seq = [n for n in w["nodes"] if n in xy]
        if t.get("oneway") == "-1":
            seq = seq[::-1]
        oneway = t.get("oneway") in ("yes", "1", "true", "-1") or t.get("junction") == "roundabout" \
            or t["highway"] in ("motorway", "motorway_link")
        lanes = osm_lanes_per_direction(t) or lanes0
        from .osm import _speed
        speed = _speed(t.get("maxspeed"), 70 if t["highway"].endswith("_link") else DEFAULT_SPEED[kind])
        start = 0
        for i in range(1, len(seq)):
            if seq[i] in split or i == len(seq) - 1:
                piece = seq[start:i + 1]
                u, v = attach(piece[0]), attach(piece[-1])
                if u != v:
                    geom = [list(xy[n]) for n in piece]
                    L = sum(math.dist(a, b) for a, b in zip(geom[:-1], geom[1:]))
                    net.add_road(u, v, kind=kind, lanes=min(lanes, 4), speed_kph=speed, oneway=oneway,
                                 cap_per_lane=float(cpl), name=t.get("name") or t.get("ref") or "", length_m=L,
                                 geom=geom, source=f"osm:way/{w['id']}", protected=(kind == "motorway"))
                    added += 1; km += L
                start = i
    # dual carriageways that both stop at the edge of the data: join their loose ends
    deg = Counter()
    for r in net.roads.values():
        deg[r.u] += 1; deg[r.v] += 1
    ends = {node_of[w["nodes"][i]] for w in missing if OSM_CLASS[w["tags"]["highway"]][0] in ("motorway", "trunk")
            for i in (0, -1) if w["nodes"][i] in node_of}
    loose = [nid for nid in ends if deg[nid] == 1]
    merged = 0
    for i, a in enumerate(loose):
        for b in loose[i + 1:]:
            na, nb = net.nodes.get(a), net.nodes.get(b)
            if na is None or nb is None or math.hypot(na.x - nb.x, na.y - nb.y) > pair_m:
                continue
            for r in net.roads.values():
                if r.u == b: r.u = a
                if r.v == b: r.v = a
            del net.nodes[b]
            merged += 1
            break
    # a carriageway whose continuation lies outside the data: link it to the nearest main road
    deg = Counter()
    for r in net.roads.values():
        deg[r.u] += 1; deg[r.v] += 1
    linked = 0
    for nid in [n for n in ends if n in net.nodes and deg[n] == 1]:
        road = next(r for r in net.roads.values() if nid in (r.u, r.v))
        n = net.nodes[nid]
        best = None
        for r in net.roads.values():
            if r.id == road.id or r.kind not in ("motorway", "trunk") or r.source == road.source:
                continue
            for e in (r.u, r.v):
                m = net.nodes[e]
                d = math.hypot(m.x - n.x, m.y - n.y)
                if d <= link_m and (best is None or d < best[0]):
                    best = (d, e)
        if best:
            a, b = (nid, best[1]) if road.v == nid else (best[1], nid)   # keep the direction of travel
            net.add_road(a, b, kind=road.kind, lanes=road.lanes, speed_kph=road.speed_kph, oneway=road.oneway,
                         cap_per_lane=road.cap_per_lane, name=road.name, length_m=max(best[0], 1.0),
                         source="link:edge of OSM data", protected=road.protected)
            linked += 1
    net.version += 1
    return {"added_roads": added, "added_km": round(km / 1000, 1), "joins": attached, "carriageway_ends_joined": merged,
            "edge_links": linked}


def repair_traps(net, link_m: float = 400.0, kinds=("motorway", "trunk", "arterial", "collector", "local"),
                 max_angle: float = 70.0, rounds: int = 5) -> int:
    """Link one-way dead ends back into the network.

    Joining two data sets leaves some one-way carriageways ending where nothing
    leads on (or starting where nothing leads in), so traffic could drive in
    but never out. Each such end is linked, in its direction of travel, to the
    nearest node within `link_m` that is properly connected (in the largest
    strongly connected part of the drivable network). Returns links made.
    """
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    made = 0
    for _ in range(rounds):
        ids = sorted(net.nodes)
        ix = {nid: k for k, nid in enumerate(ids)}
        t, h, into, outof = [], [], {}, {}
        for r in net.roads.values():
            if not r.drive or r.kind == "connector":
                continue
            dirs = [(r.u, r.v)] if r.oneway else [(r.u, r.v), (r.v, r.u)]
            for a, b in dirs:
                t.append(ix[a]); h.append(ix[b])
                outof.setdefault(a, []).append((r, b)); into.setdefault(b, []).append((r, a))
        g = csr_matrix((np.ones(len(t)), (t, h)), shape=(len(ids), len(ids)))
        _, lab = connected_components(g, directed=True, connection="strong")
        main = np.bincount(lab).argmax()
        good = [nid for nid in ids if lab[ix[nid]] == main]
        if not good:
            return made
        tree = cKDTree([(net.nodes[nid].x, net.nodes[nid].y) for nid in good])
        added = 0
        for nid in ids:
            if lab[ix[nid]] == main or net.nodes[nid].kind != "junction":
                continue
            dead_out, dead_in = nid in into and nid not in outof, nid in outof and nid not in into
            if not (dead_out or dead_in):
                continue
            r, other = (into[nid] if dead_out else outof[nid])[0]
            if r.kind not in kinds:
                continue
            n, o = net.nodes[nid], net.nodes[other]
            heading = _heading((o.x, o.y), (n.x, n.y)) if dead_out else _heading((n.x, n.y), (o.x, o.y))
            best = None
            for k in tree.query_ball_point((n.x, n.y), link_m):
                m = net.nodes[good[k]]
                d = math.hypot(m.x - n.x, m.y - n.y)
                if d < 1:
                    continue
                b = _heading((n.x, n.y), (m.x, m.y)) if dead_out else _heading((m.x, m.y), (n.x, n.y))
                diff = abs(b - heading) % 360
                if min(diff, 360 - diff) <= max_angle and (best is None or d < best[0]):
                    best = (d, good[k])
            if best is None:
                continue
            a, b = (nid, best[1]) if dead_out else (best[1], nid)
            net.add_road(a, b, kind=r.kind, lanes=r.lanes, speed_kph=r.speed_kph, oneway=True,
                         cap_per_lane=r.cap_per_lane, name=r.name, source="link:one-way dead end")
            added += 1
        made += added
        if not added:
            break
    return made
