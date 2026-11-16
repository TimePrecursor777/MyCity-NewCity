"""Import a real road network from OpenStreetMap.

Two ways in:
  1. fetch_overpass(bbox)   downloads from the Overpass API (needs internet)
  2. parse_overpass(json)   reads a file you saved yourself, e.g. from
     https://overpass-turbo.eu with the query in OVERPASS_QUERY

Roads are split at junctions, projected to NZTM2000 (EPSG:2193) metres, and
classified with NZ defaults for lanes, speed and capacity where OSM tags are
missing. Every road keeps its OSM way id in `source`, so you can trace it back.

OpenStreetMap data is (c) OpenStreetMap contributors, ODbL licence.
"""
from __future__ import annotations

import json
import math
import re
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

import numpy as np

from ..core.city import City, Zone
from ..core.network import Network, ROAD_CLASSES
from ..core.registry import register

# Hamilton City, roughly: (south, west, north, east) in degrees
HAMILTON_BBOX = (-37.865, 175.185, -37.700, 175.360)

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
OVERPASS_QUERY = """[out:json][timeout:300];
(
  way["highway"~"^(motorway|motorway_link|trunk|trunk_link|primary|primary_link|secondary|secondary_link|tertiary|tertiary_link|residential|unclassified|living_street|footway|cycleway|path|pedestrian)$"]({s},{w},{n},{e});
);
(._;>;);
out body;"""

HIGHWAY_CLASS = {
    "motorway": "motorway", "motorway_link": "motorway",
    "trunk": "trunk", "trunk_link": "trunk",
    "primary": "arterial", "primary_link": "arterial",
    "secondary": "arterial", "secondary_link": "arterial",
    "tertiary": "collector", "tertiary_link": "collector",
    "residential": "local", "unclassified": "local", "living_street": "local",
    "footway": "path", "cycleway": "path", "path": "path", "pedestrian": "path",
}


def fetch_overpass(bbox=HAMILTON_BBOX, cache: str | Path | None = "data/cache/osm_hamilton.json",
                   url: str = OVERPASS_URL, timeout: int = 360) -> dict:
    if cache and Path(cache).exists():
        return json.loads(Path(cache).read_text())
    s, w, n, e = bbox
    q = OVERPASS_QUERY.format(s=s, w=w, n=n, e=e)
    req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(),
                                 headers={"User-Agent": "redrawn-city-planner/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read())
    if cache:
        Path(cache).parent.mkdir(parents=True, exist_ok=True)
        Path(cache).write_text(json.dumps(data))
    return data


def _speed(tag: str | None, default: float) -> float:
    if not tag:
        return default
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*(mph)?", tag)
    if not m:
        return default
    v = float(m.group(1))
    return v * 1.609 if m.group(2) else v


def _lanes(tags: dict, oneway: bool, default: int) -> int:
    for key in ("lanes:forward", "lanes"):
        t = tags.get(key)
        if t:
            try:
                total = int(float(t.split(";")[0]))
            except ValueError:
                continue
            if key == "lanes:forward" or oneway:
                return max(total, 1)
            return max(total // 2, 1)
    return default


def parse_overpass(data: dict, name: str = "Hamilton", include_paths: bool = True) -> Network:
    from pyproj import Transformer
    tr = Transformer.from_crs("EPSG:4326", "EPSG:2193", always_xy=True)
    nodes = {el["id"]: (el["lon"], el["lat"]) for el in data["elements"] if el["type"] == "node"}
    ways = [el for el in data["elements"] if el["type"] == "way" and el.get("tags", {}).get("highway") in HIGHWAY_CLASS]
    if not include_paths:
        ways = [w for w in ways if HIGHWAY_CLASS[w["tags"]["highway"]] != "path"]

    use = defaultdict(int)
    for w in ways:
        for k, nid in enumerate(w["nodes"]):
            use[nid] += 2 if k in (0, len(w["nodes"]) - 1) else 1
    ids = list(nodes)
    lon = np.array([nodes[i][0] for i in ids]); lat = np.array([nodes[i][1] for i in ids])
    X, Y = tr.transform(lon, lat)
    xy = {i: (float(x), float(y)) for i, x, y in zip(ids, X, Y)}

    net = Network()
    osm_to_node: dict[int, int] = {}

    def node_for(osm_id):
        if osm_id not in osm_to_node:
            x, y = xy[osm_id]
            osm_to_node[osm_id] = net.add_node(x, y).id
        return osm_to_node[osm_id]

    for w in ways:
        t = w["tags"]
        kind = HIGHWAY_CLASS[t["highway"]]
        d = ROAD_CLASSES[kind]
        ow_tag = t.get("oneway", "no")
        oneway = ow_tag in ("yes", "1", "true", "-1") or t["highway"] in ("motorway", "motorway_link")
        seq = [n for n in w["nodes"] if n in xy]
        if ow_tag == "-1":
            seq = seq[::-1]
        if len(seq) < 2:
            continue
        lanes = 0 if kind == "path" else _lanes(t, oneway, max(d["lanes"] // (1 if oneway else 1), 1))
        speed = 0 if kind == "path" else _speed(t.get("maxspeed"), d["speed_kph"])
        walk = t.get("foot") != "no" and kind not in ("motorway",)
        start = 0
        for k in range(1, len(seq)):
            if use[seq[k]] > 1 or k == len(seq) - 1:
                part = seq[start:k + 1]
                if part[0] != part[-1]:
                    geom = [list(xy[p]) for p in part]
                    length = sum(math.dist(a, b) for a, b in zip(geom[:-1], geom[1:]))
                    net.add_road(node_for(part[0]), node_for(part[-1]), kind=kind, lanes=lanes,
                                 speed_kph=speed, oneway=oneway, name=t.get("name", ""), walk=walk,
                                 drive=kind != "path", length_m=length, geom=geom,
                                 source=f"osm:way/{w['id']}")
                start = k
    _keep_largest_component(net)
    return net


def _keep_largest_component(net: Network):
    """Drop islands of road not joined to the main network."""
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components
    ids = sorted(net.nodes)
    idx = {n: k for k, n in enumerate(ids)}
    rows = [idx[r.u] for r in net.roads.values()]
    cols = [idx[r.v] for r in net.roads.values()]
    g = csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(len(ids), len(ids)))
    _, lab = connected_components(g, directed=False)
    main = np.bincount(lab).argmax()
    keep = {n for n, l in zip(ids, lab) if l == main}
    for rid in [r.id for r in net.roads.values() if r.u not in keep]:
        del net.roads[rid]
    for nid in [n for n in net.nodes if n not in keep]:
        del net.nodes[nid]
    net.version += 1


def load_zones_csv(path: str | Path) -> list[Zone]:
    """Zones from a CSV with columns: name, lat, lon, area_km2, population, jobs[, land_use].

    For Hamilton, build this from Stats NZ census SA2 data (usually resident
    population) and the Business Demography employee counts by SA2.
    See docs/DATA.md.
    """
    import csv
    from pyproj import Transformer
    tr = Transformer.from_crs("EPSG:4326", "EPSG:2193", always_xy=True)
    zones = []
    with open(path, newline="", encoding="utf-8") as f:
        for k, row in enumerate(csv.DictReader(f)):
            x, y = tr.transform(float(row["lon"]), float(row["lat"]))
            zones.append(Zone(k, row["name"], x, y, float(row["area_km2"]) * 1e6,
                              float(row["population"]), float(row.get("jobs") or 0),
                              row.get("land_use") or "residential", source=f"csv:{Path(path).name}"))
    return zones


def estimate_zones(net: Network, population: float, jobs: float, cell_m: float = 1000) -> list[Zone]:
    """Fallback when no census file is given: grid zones weighted by street length.

    Residents follow local-street length, jobs follow arterial/collector length.
    This is a rough ESTIMATE and is labelled as such in the app.
    """
    x0, y0, x1, y1 = net.bounds()
    res, job = defaultdict(float), defaultdict(float)
    for r in net.roads.values():
        a, b = net.nodes[r.u], net.nodes[r.v]
        cell = (int(((a.x + b.x) / 2 - x0) // cell_m), int(((a.y + b.y) / 2 - y0) // cell_m))
        if r.kind == "local":
            res[cell] += r.length_m
        elif r.kind in ("arterial", "collector"):
            job[cell] += r.length_m
    cells = sorted(set(res) | set(job))
    rt, jt = sum(res.values()) or 1, sum(job.values()) or 1
    zones = []
    for k, c in enumerate(cells):
        p = population * res[c] / rt
        j = jobs * job[c] / jt
        if p + j < 20:
            continue
        zones.append(Zone(len(zones), f"Cell {c[0]},{c[1]}", x0 + (c[0] + .5) * cell_m, y0 + (c[1] + .5) * cell_m,
                          cell_m ** 2, round(p), round(j), source="estimate:street-length"))
    return zones


@register("importer", "osm")
def build(path: str | None = None, bbox=HAMILTON_BBOX, zones_csv: str | None = None,
          population: float = 190_000, jobs: float = 100_000, name: str = "Hamilton") -> City:
    data = json.loads(Path(path).read_text()) if path else fetch_overpass(bbox)
    net = parse_overpass(data, name)
    city = City(name, net, meta={"source": "OpenStreetMap", "bbox": list(bbox)})
    zs = load_zones_csv(zones_csv) if zones_csv else estimate_zones(net, population, jobs)
    for z in zs:
        city.zones[z.id] = z
    city.connect_zones()
    return city
