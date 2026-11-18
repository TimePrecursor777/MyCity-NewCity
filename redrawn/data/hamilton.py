"""Build the Hamilton (Kirikiriroa) model from official open data.

Sources (all open data, CC BY 4.0):
  Roads           Hamilton City Council "Master Roads": road class and posted speed limit
                  for every road segment in and around the city
  Population      Stats NZ Census 2023 usual resident population by SA2,
                  as published by Hamilton City Council
  Jobs            Stats NZ Business Demography Statistics (Feb 2023):
                  employee count by SA2
  City boundary   Hamilton City Council

Lane counts are not in the council data, so they are assumed from road class
(see LANES below) and corrected later by calibration against traffic counts.

Run `python -m redrawn hamilton` to download everything and build the city.
"""
from __future__ import annotations

import csv
import json
import math
import re
from collections import defaultdict
from pathlib import Path

import numpy as np

from ..core.city import City, Zone
from ..core.network import Network
from ..core.registry import register

RAW = Path("data/raw/hamilton")
OUT = Path("data/hamilton")

# council class -> (model class, lanes each way, per-lane capacity veh/h)
# Capacities are urban, intersection-controlled planning values; calibration adjusts them.
LANES = {
    "Expressway":          ("motorway", 2, 1900),
    "State Highway":       ("trunk", 1, 1300),
    "Major Arterial Road": ("arterial", 2, 900),
    "Minor Arterial Road": ("arterial", 1, 1000),
    "Collector Road":      ("collector", 1, 800),
    "Local Road":          ("local", 1, 600),
}

BD_URL = ("https://www.stats.govt.nz/assets/Uploads/New-Zealand-business-demography-statistics/"
          "New-Zealand-business-demography-statistics-At-February-2026/Download-data/"
          "geographic-units-by-industry-and-statistical-area-2000-2026-descending-order.zip")


def _features(name: str, raw: Path = RAW) -> list[dict]:
    return json.loads((raw / f"{name}.geojson").read_text())["features"]


def city_boundary(raw: Path = RAW):
    from shapely.geometry import shape
    from shapely.ops import unary_union
    return unary_union([shape(f["geometry"]) for f in _features("city_boundary", raw) if f["geometry"]])


def _speed(s: str | None) -> float | None:
    m = re.search(r"(\d+)", s or "")
    return float(m.group(1)) if m else None


# ---------------------------------------------------------------- network
RANK = {"Local Road": 0, "Collector Road": 1, "Minor Arterial Road": 2, "Major Arterial Road": 3, "State Highway": 4}


def _hierarchy_2026(raw: Path = RAW) -> dict[str, str]:
    """Road name -> class in the council's 2026 road hierarchy (Hamilton City roads only)."""
    out = {}
    p = raw / "road_hierarchy.geojson"
    if not p.exists():
        return out
    for f in _features("road_hierarchy", raw):
        q = f["properties"]
        name, cls = q.get("FIRST_ROAD_NAME") or "", q.get("FIRST_Road_Classification") or ""
        if name and RANK.get(cls, -1) > RANK.get(out.get(name, ""), -1):
            out[name] = cls
    return out

OSM_FILE = OUT / "osm_hamilton.json.gz"


def load_osm(path: Path = OSM_FILE) -> dict | None:
    """The OpenStreetMap extract (Overpass JSON, gzipped), if present."""
    import gzip
    if not Path(path).exists():
        return None
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def build_network(raw: Path = RAW, buffer_m: float = 2500, snap_m: float = 1.0, gap_m: float = 3.0,
                  osm: dict | None = None, report: dict | None = None):
    """Roads within `buffer_m` of the city boundary, joined into a network.

    Segments are joined only at their END points (council segments are split at
    intersections), so roads that cross on bridges or overpasses stay apart.
    Dead ends within `gap_m` of another segment's end are joined too, which
    fixes small digitising gaps.
    """
    from shapely.geometry import LineString
    from shapely.prepared import prep
    from scipy.spatial import cKDTree

    boundary = city_boundary(raw)
    area = prep(boundary.buffer(buffer_m))
    inside = prep(boundary)
    upgrade = _hierarchy_2026(raw)
    segs = []
    for f in _features("roads", raw):
        g = f["geometry"]
        if not g or g["type"] != "LineString" or len(g["coordinates"]) < 2:
            continue
        if not area.intersects(LineString(g["coordinates"])):
            continue
        segs.append(f)

    ends = np.array([c for f in segs for c in (f["geometry"]["coordinates"][0], f["geometry"]["coordinates"][-1])])
    n = len(ends)
    parent = np.arange(n)

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    tree = cKDTree(ends)
    for a, b in tree.query_pairs(snap_m):
        parent[find(a)] = find(b)
    # close small gaps at dead ends
    roots = np.array([find(i) for i in range(n)])
    deg = np.bincount(roots, minlength=n)
    for i in np.flatnonzero(deg[roots] == 1):
        d, j = tree.query(ends[i], k=4)
        for dd, jj in zip(np.atleast_1d(d)[1:], np.atleast_1d(j)[1:]):
            if dd <= gap_m and find(jj) != find(i) and jj // 2 != i // 2:
                parent[find(i)] = find(jj)
                break

    net = Network()
    node_of: dict[int, int] = {}
    groups = defaultdict(list)
    for i in range(n):
        groups[find(i)].append(i)
    for root, members in groups.items():
        x, y = ends[members].mean(axis=0)
        nid = net.add_node(float(x), float(y)).id
        for m in members:
            node_of[m] = nid

    # "Road Designation" segments repeat a real road to carry its state highway
    # name (e.g. "State Highway 23" on top of Massey Street). Drop the copy where
    # the real road is there, keeping the state highway speed limit if it has one.
    real = {}
    for k, f in enumerate(segs):
        if f["properties"].get("RoadNameClass") != "Road Designation":
            real.setdefault(frozenset((node_of[2 * k], node_of[2 * k + 1])), k)
    sh_speed, sh_ref, dropped = {}, {}, 0
    for k, f in enumerate(segs):
        p = f["properties"]
        twin = real.get(frozenset((node_of[2 * k], node_of[2 * k + 1])))
        if p.get("RoadNameClass") == "Road Designation" and twin is not None:
            if "StateHighway" in (p.get("SpeedLimit") or ""):
                sh_speed[twin] = _speed(p.get("SpeedLimit"))
            sh_ref[twin] = p.get("RoadName") or ""
            dropped += 1
            segs[k] = None
    if report is not None:
        report["designation_copies_dropped"] = dropped

    for k, f in enumerate(segs):
        if f is None:
            continue
        p = f["properties"]
        u, v = node_of[2 * k], node_of[2 * k + 1]
        if u == v:
            continue
        cls = p.get("RoadClassification") or "Local Road"
        name = p.get("RoadName") or ""
        newer = upgrade.get(name)
        if newer and RANK.get(newer, 0) > RANK.get(cls, 0) and cls != "State Highway":
            from shapely.geometry import Point
            mid = f["geometry"]["coordinates"][len(f["geometry"]["coordinates"]) // 2]
            if inside.contains(Point(mid)):
                cls = newer     # council's 2026 road hierarchy rates this road higher than the 2018 file
        posted = sh_speed.get(k) or _speed(p.get("SpeedLimit"))
        # The Waikato Expressway is mostly labelled "State Highway 1" at 100+ km/h
        key = "Expressway" if ("Expressway" in name or (cls == "State Highway" and (posted or 0) >= 100)) else cls
        kind, lanes, cpl = LANES.get(key, LANES["Local Road"])
        speed = posted or {"motorway": 100, "trunk": 80}.get(kind, 50)
        if kind == "motorway" and speed < 80:
            speed = 100.0   # the council file records parts of the Expressway at 50 km/h (a placeholder)
        coords = f["geometry"]["coordinates"]
        geom = [[float(x), float(y)] for x, y in coords]
        length = sum(math.dist(a, b) for a, b in zip(geom[:-1], geom[1:]))
        net.add_road(u, v, kind=kind, lanes=lanes, speed_kph=speed, cap_per_lane=float(cpl),
                     name=name, ref=sh_ref.get(k, ""), length_m=length, geom=geom, source=f"hcc:master_roads/{p.get('ID')}",
                     protected=(kind == "motorway"))
    if osm is not None:
        # roads the council file predates, e.g. the Hamilton section of the Waikato Expressway (2022)
        from .conflate import add_missing_roads
        r = add_missing_roads(net, osm, area)
        if report is not None:
            report["added_from_osm"] = r
    from .conflate import repair_traps
    traps = repair_traps(net)
    if report is not None:
        report["one_way_dead_ends_linked"] = traps
    from .osm import _keep_largest_component
    _keep_largest_component(net)
    return net


# ---------------------------------------------------------------- zones
def extract_jobs(zip_path: str | Path, sa2_codes: set[str], year: int = 2023) -> dict[str, float]:
    """Employee counts by SA2 from the Stats NZ business demography CSV (inside the zip)."""
    import io
    import zipfile
    out: dict[str, float] = {}
    z = zipfile.ZipFile(zip_path)
    member = next(i for i in z.infolist() if i.filename.endswith(".csv"))
    with z.open(member) as fh:
        for row in csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8")):
            if row["anzsic06"] == "Total" and row["year"] == str(year) and row["Area"][:1] == "A" \
                    and row["Area"][1:] in sa2_codes:
                out[row["Area"][1:]] = float(row["ec_count"] or 0)
    return out


def build_zone_table(raw: Path = RAW, bd_zip: str | Path | None = None, year: int = 2023,
                     out: Path = OUT / "zones_2023.csv") -> Path:
    """Write the zones table (one row per SA2) used to build the model."""
    from shapely.geometry import shape
    rows = []
    feats = _features("population_sa2", raw)
    codes = {f["properties"]["SA22023_V1"] for f in feats}
    jobs = extract_jobs(bd_zip, codes, year) if bd_zip else {}
    for f in feats:
        p = f["properties"]
        g = shape(f["geometry"])
        c = g.centroid if g.contains(g.centroid) else g.representative_point()
        rows.append({"code": p["SA22023_V1"], "name": p["SA22023__1"], "x": round(c.x, 1), "y": round(c.y, 1),
                     "area_km2": round(float(p.get("LAND_AREA_") or g.area / 1e6), 4),
                     "population": int(p["VAR_1_3"] or 0),       # 2023 census usually resident population
                     "population_2018": int(p["VAR_1_2"] or 0),
                     "jobs": int(jobs.get(p["SA22023_V1"], 0))})
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(sorted(rows, key=lambda r: r["code"]))
    return out


def load_zones(table: Path = OUT / "zones_2023.csv", raw: Path = RAW) -> list[Zone]:
    from shapely.geometry import shape
    outlines = {}
    if (raw / "population_sa2.geojson").exists():
        for f in _features("population_sa2", raw):
            g = shape(f["geometry"]).simplify(25)
            poly = max(getattr(g, "geoms", [g]), key=lambda q: q.area)
            outlines[f["properties"]["SA22023_V1"]] = [[round(x, 1), round(y, 1)] for x, y in poly.exterior.coords]
    zones = []
    with open(table, encoding="utf-8") as fh:
        for k, r in enumerate(csv.DictReader(fh)):
            pop, jobs = float(r["population"]), float(r["jobs"])
            zones.append(Zone(k, r["name"], float(r["x"]), float(r["y"]), float(r["area_km2"]) * 1e6,
                              population=pop, jobs=jobs,
                              land_use="commercial" if jobs > pop else "residential",
                              source="Stats NZ Census 2023 (population), Business Demography 2023 (employees)",
                              code=r["code"], geom=outlines.get(r["code"]), max_density_pph=150.0))
    return zones


# ---------------------------------------------------------------- gateways
def add_gateways(city: City, boundary=None, min_class=("motorway", "trunk", "arterial"),
                 peak_share: float = 0.09, inbound_share: float = 0.6, counts: list[dict] | None = None,
                 min_outside_m: float = 1000):
    """External zones where main roads leave the modelled area.

    Each gateway's peak-hour traffic is sized from the nearest traffic count on
    the same road (within 4 km), else from a default for its road class. AM
    peak hour = `peak_share` of daily traffic, with `inbound_share` heading
    into the city.
    """
    from shapely.geometry import Point
    net = city.network
    defaults = {"motorway": 20000, "trunk": 12000, "arterial": 6000, "collector": 3000, "local": 1500}
    gid = max(city.zones, default=-1) + 1
    made = []
    adj = defaultdict(list)
    for r in net.roads.values():
        adj[r.u].append(r); adj[r.v].append(r)
    _d: dict[int, float] = {}

    def dist(nid):
        if nid not in _d:
            n = net.nodes[nid]
            _d[nid] = boundary.distance(Point(n.x, n.y)) if boundary is not None else 0.0
        return _d[nid]

    # A gateway is the outermost point of a main road: outside the city, and no
    # main road continues further out from it.
    counted = defaultdict(list)
    for c in counts or []:
        for nm in {c["road"], c.get("sh_road") or c["road"]}:
            counted[_norm(nm)].append((c["x"], c["y"]))

    def has_count_near(name, x, y):
        return any(math.dist((x, y), q) < 4000 for q in counted.get(_norm(name), []))

    cands = []
    for r in net.roads.values():
        if r.kind == "connector" or not r.drive:
            continue
        if not r.source.startswith("hcc:"):
            continue     # added roads can stop where the OpenStreetMap extract does; the council file covers the area
        if r.kind not in min_class and not any(has_count_near(nm, net.nodes[r.u].x, net.nodes[r.u].y) for nm in (r.name, r.ref) if nm):
            continue
        for end in (r.u, r.v):
            d = dist(end)
            if d < min_outside_m:
                continue
            main_here = [o for o in adj[end] if o.kind != "connector" and o.drive
                         and (o.kind in min_class or _same_road(o.name, r.name))]
            if len({o.v if o.u == end else o.u for o in main_here}) > 1:
                continue     # a junction on a main road, not where it leaves the map
            out_end = r.v if r.u == end else r.u
            if dist(out_end) > d:
                continue     # this road itself carries on further out
            further = any(o.id != r.id and o.kind != "connector" and (o.kind in min_class or _same_road(o.name, r.name))
                          and dist(o.u if o.v == end else o.v) > d for o in adj[end])
            if not further:
                cands.append((d, end, r))
    accepted: list[tuple[float, float]] = []
    for d, end, r in sorted(cands, key=lambda t: (-t[0], t[1])):
        nd = net.nodes[end]
        if any(math.dist((nd.x, nd.y), a) < 2500 for a in accepted):
            continue
        accepted.append((nd.x, nd.y))
        if True:
            adt, src = defaults[r.kind], f"default for {r.kind}"
            if counts:
                best = None
                for c in counts:
                    if any(same_road(nm, r) for nm in (c["road"], c.get("sh_road")) if nm) and \
                            math.dist((c["x"], c["y"]), (nd.x, nd.y)) < (6500 if r.kind in ("motorway", "trunk") else 4000):
                        dd = math.dist((c["x"], c["y"]), (nd.x, nd.y))
                        key = (c["year"] < 2023, dd)      # a current count beats a nearer old one
                        if best is None or key < best[0]:
                            best = (key, c)
                if best:
                    adt = best[1]["adt"] * (2 if best[1]["direction"] != "Both" else 1)
                    src = f"count site {best[1]['site']} ({best[1]['year']})"
            z = Zone(gid, f"Gateway: {r.name or r.kind}", nd.x, nd.y, 1.0, kind="external",
                     ext_in=adt * peak_share * inbound_share, ext_out=adt * peak_share * (1 - inbound_share),
                     land_use="external", protected=True, source=f"External traffic from {src}, ADT {adt:,.0f}",
                     code="SH" if r.kind in ("motorway", "trunk") else "")
            city.zones[gid] = z
            c = net.add_node(nd.x + 1, nd.y + 1, kind="centroid")
            z.centroid_node = c.id
            net.add_road(c.id, end, kind="connector", length_m=50.0, protected=True)
            made.append(z)
            gid += 1
    return made


def _norm(s: str) -> str:
    s = (s or "").upper()
    s = re.sub(r"\b(ROAD|RD|STREET|ST|DRIVE|DR|AVENUE|AVE|PLACE|PL|TERRACE|TCE|CRESCENT|CRES|WAY|LANE|LN)\b", "", s)
    s = s.replace("STATE HIGHWAY", "SH")
    return re.sub(r"[^A-Z0-9]", "", s)


def same_road(name: str, road) -> bool:
    """Does `name` refer to this road (by its name or its other name)?"""
    return _same_road(name, road.name) or _same_road(name, getattr(road, "ref", ""))


def _same_road(a: str, b: str) -> bool:
    na, nb = _norm(a), _norm(b)
    return bool(na) and bool(nb) and (na == nb or na in nb or nb in na)


# ---------------------------------------------------------------- observations
def load_counts(raw: Path = RAW, year: int = 2023, fallback_years=(2022, 2019, 2018)) -> list[dict]:
    """Traffic count sites: average daily traffic (ADT) for `year`, or the nearest earlier normal year."""
    out = []
    for f in _features("traffic_counts", raw):
        p = f["properties"]
        if not f.get("geometry"):
            continue
        adt, used = None, None
        for y in (year,) + tuple(fallback_years):
            v = p.get(f"Year{y}")
            if v:
                adt, used = float(v), y
                break
        if not adt:
            continue
        x, y_ = f["geometry"]["coordinates"][:2]
        out.append({"site": str(p.get("Site_Number")), "road": p.get("Site_Name") or "", "where": p.get("Site_Location") or "",
                    "direction": p.get("Direction") or "Both", "adt": adt, "year": used, "x": float(x), "y": float(y_),
                    "type": p.get("Count_Year_Post2018") or ""})
    return out


def load_travel_times(raw: Path = RAW) -> list[dict]:
    """AM peak 2025 measured link travel times (seconds) with their route geometry."""
    out = []
    for f in _features("travel_times_am", raw):
        p = f["properties"]
        g = f.get("geometry")
        if not g or not p.get("Link_Delay_AM_2025_TravelTime"):
            continue
        lines = g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]
        pts = [pt for line in lines for pt in line]
        out.append({"id": p["Link_AM_2025_id"], "name": p.get("Link_AM_2025_name") or "",
                    "direction": p.get("Link_AM_2025_direction") or "",
                    "time_s": float(p["Link_Delay_AM_2025_TravelTime"]),
                    "delay_s": float(p.get("Link_Delay_AM_2025_Delay") or 0),
                    "samples": int(float(p.get("Link_Delay_AM_2025_Count") or 0)),
                    "los": p.get("LOS"), "start": pts[0][:2], "end": pts[-1][:2],
                    "length_m": float(p.get("Shape__Length") or 0)})
    return out


# ---------------------------------------------------------------- build
@register("importer", "hamilton")
def build(raw: str | Path = RAW, zones: str = "sa1", buffer_m: float = 2500, gateways: bool = True,
          use_osm: bool = True, use_census: bool = True) -> City:
    """zones: "sa1" (about 1,100 small census areas, more accurate) or "sa2" (68 areas, faster).

    With `use_osm` and data/hamilton/osm_hamilton.json.gz present, OpenStreetMap adds
    roads the council file lacks, lane counts, roundabouts and state highway signals.
    With `use_census` and the census commuter tables in data/hamilton/census/, real
    home-to-work and home-to-school flows replace part of the gravity model.
    """
    raw = Path(raw)
    osm = load_osm() if use_osm else None
    rep: dict = {}
    net = build_network(raw, buffer_m, osm=osm, report=rep)
    city = City("Hamilton 2023", net, meta={
        "source": "Hamilton City Council open data; Stats NZ Census 2023 and Business Demography 2023",
        "licence": "CC BY 4.0", "year": 2023, "buffer_m": buffer_m})
    zs = load_sa1_zones(raw=raw) if zones == "sa1" else load_zones(raw=raw)
    for z in zs:
        city.zones[z.id] = z
    city.meta["zones"] = zones
    if zones == "sa1":
        add_job_capacity(city, raw)
    city.connect_zones(max_connectors=3 if zones == "sa1" else 6)
    city.meta["signals_marked"] = mark_signals(city, load_signals(raw))
    if osm is not None:
        from .conflate import conflate_osm
        rep.update(conflate_osm(city, osm))
        city.meta["osm"] = rep
        city.meta["source"] += "; OpenStreetMap contributors (ODbL)"
    if gateways:
        add_gateways(city, boundary=city_boundary(raw), counts=load_all_counts(net, raw))
    if use_census and (CENSUS / "travel_to_work_sa2_2023.csv").exists():
        add_census(city, zones)
    barriers = water_barriers(raw)
    if barriers:
        city.meta["barriers"] = barriers
    return city


def water_barriers(raw: Path = RAW, min_area_m2: float = 5000.0, tol_m: float = 4.0) -> list[list[list[float]]]:
    """Outlines of rivers, streams and lakes (HCC Rivers and Lakes, CC BY 4.0) as polylines.

    Optimiser moves may not build new roads across them; existing bridges are unaffected.
    """
    from shapely.geometry import shape
    if not (raw / "rivers.geojson").exists():
        return []
    out = []
    for f in _features("rivers", raw):
        g = shape(f["geometry"])
        if g.is_empty or g.area < min_area_m2:
            continue
        for poly in getattr(g, "geoms", [g]):
            for ring in [poly.exterior, *poly.interiors]:
                out.append([[round(x, 1), round(y, 1)] for x, y in ring.simplify(tol_m).coords])
    return out


CENSUS = OUT / "census"
CENSUS_ITEMS = {   # Stats NZ on ArcGIS Online (public copies of Data Finder tables 121988 and 121971)
    "travel_to_work_sa2_2023.csv": "fedc12523d4f4da08f094cf13bb21807",
    "travel_to_education_sa2_2023.csv": "1cc7c8d8e99e4e428c3359172f49effc",
}
SA2_POINTS_URL = ("https://services2.arcgis.com/vKb0s8tBIA3bdocZ/arcgis/rest/services/"
                  "Statistical_Area_2_2025/FeatureServer/0/query")


def download_census(folder: Path = CENSUS) -> None:
    """Fetch the census commuter tables and a point for every SA2 in New Zealand."""
    import urllib.request
    from shapely.geometry import shape
    folder.mkdir(parents=True, exist_ok=True)
    for name, item in CENSUS_ITEMS.items():
        if not (folder / name).exists():
            urllib.request.urlretrieve(f"https://www.arcgis.com/sharing/rest/content/items/{item}/data", folder / name)
    pts = folder / "sa2_2025_points.csv"
    if pts.exists():
        return
    rows, off = [], 0
    while True:
        q = (f"{SA2_POINTS_URL}?where=1%3D1&outFields=SA22025_V1_00,SA22025_V1_00_NAME_ASCII&outSR=2193"
             f"&maxAllowableOffset=200&geometryPrecision=0&resultOffset={off}&resultRecordCount=1000&f=geojson")
        d = json.load(urllib.request.urlopen(q, timeout=120))
        for f in d["features"]:
            if f["geometry"]:
                g = shape(f["geometry"])
                p = g.centroid if g.centroid.within(g) else g.representative_point()
                rows.append((f["properties"]["SA22025_V1_00"], f["properties"]["SA22025_V1_00_NAME_ASCII"],
                             round(p.x), round(p.y)))
        if len(d["features"]) < 1000:
            break
        off += 1000
    with open(pts, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["sa2_code", "name", "x", "y"])
        w.writerows(rows)


def add_census(city: City, zones: str = "sa1") -> dict:
    """Attach census commuter flows (city.meta["census"]) for the census demand model."""
    from ..demand.census import build_census
    if zones == "sa1":
        with open(OUT / "zones_sa1_2023.csv", encoding="utf-8") as fh:
            sa2 = {r["code"]: r["sa2_code"] for r in csv.DictReader(fh)}
        of = {z.id: sa2[z.code] for z in city.zones.values() if z.kind != "external" and z.code in sa2}
    else:
        of = {z.id: z.code for z in city.zones.values() if z.kind != "external" and z.code}
    c = build_census(city, CENSUS / "travel_to_work_sa2_2023.csv", CENSUS / "travel_to_education_sa2_2023.csv",
                     CENSUS / "sa2_2025_points.csv", of)
    city.meta["census"] = c
    city.meta["census_sa2"] = {str(k): v for k, v in of.items()}
    city.meta["source"] += "; Stats NZ 2023 Census commuting by SA2"
    return c["notes"]


SIGNALS_URL = "https://services1.arcgis.com/R6s0QqCMQdwKY6yp/arcgis/rest/services/Traffic_Signal_Site_Location/FeatureServer/0"


def load_signals(raw: Path = RAW) -> list[dict]:
    """Signalised intersections (Hamilton City Council). Table with NZTM Easting/Northing."""
    p = raw / "traffic_signals.geojson"
    if not p.exists():
        from .arcgis import download_layer
        download_layer(SIGNALS_URL, p)
    out = []
    for f in json.loads(p.read_text())["features"]:
        q = f["properties"]
        if q.get("Easting") and q.get("Northing"):
            out.append({"site": q.get("Site_Number"), "roads": [q.get(k) or "" for k in ("Road_1", "Road_2", "Road_3")],
                        "type": q.get("Site_Type") or "", "x": float(q["Easting"]), "y": float(q["Northing"])})
    return out


def mark_signals(city: City, signals: list[dict], delay_s: float = 20.0, max_m: float = 60.0) -> int:
    """Tag the junction at each signal site, preferring one where the named roads meet."""
    net = city.network
    names = defaultdict(set)
    for r in net.roads.values():
        if r.kind != "connector":
            names[r.u].add(r.name); names[r.v].add(r.name)
    cand = [n for n in net.nodes.values() if n.kind == "junction" and len(names[n.id]) >= 1]
    xy = np.array([[n.x, n.y] for n in cand])
    hit = 0
    for s in signals:
        d = np.hypot(xy[:, 0] - s["x"], xy[:, 1] - s["y"])
        best, score = None, -1
        for k in np.argsort(d)[:12]:
            if d[k] > max_m:
                break
            n = cand[int(k)]
            sc = sum(any(_same_road(rn, nm) for nm in names[n.id]) for rn in s["roads"] if rn)
            if sc > score:
                best, score = n, sc
        if best is not None:
            best.control, best.delay_s = "signal", delay_s
            hit += 1
    net.version += 1
    return hit


# Relative jobs per hectare of District Plan zone, used only to split each SA2's
# known employee count among its SA1s (the SA2 totals stay exactly as Stats NZ reports).
JOB_ZONE_WEIGHT = [
    ("Central City", 6.0), ("Business", 3.0), ("Town Centre", 3.0), ("Industrial", 1.5), ("Ruakura", 1.5),
    ("Major Facilities", 3.0), ("University", 3.0), ("Community Facilities", 1.0), ("Knowledge", 2.0),
]
HOME_JOBS_PER_RESIDENT = 0.05   # schools, dairies, home businesses spread through residential areas


def build_sa1_table(raw: Path = RAW, sa2_table: Path = OUT / "zones_2023.csv",
                    out: Path = OUT / "zones_sa1_2023.csv") -> Path:
    """Write SA1-level zones: census population per SA1, SA2 employees split by business-zoned land."""
    from shapely.geometry import shape
    from shapely.strtree import STRtree
    sa2 = {r["name"]: r for r in csv.DictReader(open(sa2_table, encoding="utf-8"))}
    zon = [(shape(f["geometry"]), _job_weight(f["properties"].get("Zone_Description") or ""))
           for f in _features("zoning", raw) if f.get("geometry")]
    zon = [(g.buffer(0) if not g.is_valid else g, w) for g, w in zon if w > 0]
    tree = STRtree([g for g, _ in zon])
    rows = []
    for f in _features("population_sa1", raw):
        p = f["properties"]
        g = shape(f["geometry"])
        g = g if g.is_valid else g.buffer(0)
        c = g.centroid if g.contains(g.centroid) else g.representative_point()
        w = 0.0
        for k in tree.query(g):
            zg, zw = zon[int(k)]
            w += zw * g.intersection(zg).area / 1e4
        pop = max(int(p.get("C23_Usual_Res_Pop_Tot") or 0), 0)
        rows.append({"code": p["SA12023_V1_00"], "sa2_name": p["SA22023_name"], "x": round(c.x, 1), "y": round(c.y, 1),
                     "area_km2": round(g.area / 1e6, 5), "population": pop,
                     "_w": w + HOME_JOBS_PER_RESIDENT * pop})
    by2 = defaultdict(list)
    for r in rows:
        by2[r["sa2_name"]].append(r)
    for name, rs in by2.items():
        total = float(sa2[name]["jobs"]) if name in sa2 else 0.0
        W = sum(r["_w"] for r in rs) or 1.0
        for r in rs:
            r["jobs"] = round(total * r["_w"] / W, 1)
            r["sa2_code"] = sa2[name]["code"] if name in sa2 else ""
    for r in rows:
        r.pop("_w")
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["code", "sa2_code", "sa2_name", "x", "y", "area_km2", "population", "jobs"])
        w.writeheader(); w.writerows(sorted(rows, key=lambda r: r["code"]))
    return out


# Assumed jobs per hectare a District Plan zone can hold at full build-out. These are planning
# assumptions, not measurements: change them to test other densities. Land that matches none of
# them (mostly residential) holds a few home and local jobs.
JOB_CAPACITY_PER_HA = [
    ("Central City", 300.0), ("Town Centre", 120.0), ("Major Facilities", 100.0), ("University", 100.0),
    ("Business", 80.0), ("Knowledge", 80.0), ("Industrial", 40.0), ("Ruakura", 40.0),
    ("Community Facilities", 40.0),
]
OTHER_JOBS_PER_HA = 5.0


def _job_capacity_per_ha(desc: str) -> float:
    for key, cap in JOB_CAPACITY_PER_HA:
        if key.lower() in desc.lower():
            return cap
    return 0.0


def add_job_capacity(city: City, raw: Path = RAW) -> int:
    """Set `Zone.max_jobs` from District Plan zoning: hectares of each zone type times an assumed
    jobs-per-hectare, plus a small allowance on other land. A zone is never capped below the jobs it
    already has. Returns the number of zones set."""
    from shapely.geometry import shape
    from shapely.strtree import STRtree
    zon = [(shape(f["geometry"]), _job_capacity_per_ha(f["properties"].get("Zone_Description") or ""))
           for f in _features("zoning", raw) if f.get("geometry")]
    zon = [(g.buffer(0) if not g.is_valid else g, c) for g, c in zon]
    tree = STRtree([g for g, _ in zon])
    by_code = {z.code: z for z in city.zones.values() if z.code}
    n = 0
    for f in _features("population_sa1", raw):
        z = by_code.get(f["properties"]["SA12023_V1_00"])
        if z is None:
            continue
        g = shape(f["geometry"])
        g = g if g.is_valid else g.buffer(0)
        matched, cap = 0.0, 0.0
        for k in tree.query(g):
            zg, c = zon[int(k)]
            if c > 0:
                a = g.intersection(zg).area
                matched += a
                cap += c * a / 1e4
        cap += OTHER_JOBS_PER_HA * max(g.area - matched, 0.0) / 1e4
        z.max_jobs = round(max(cap, z.jobs), 1)
        n += 1
    city.meta["job_capacity"] = {"per_ha": dict(JOB_CAPACITY_PER_HA), "other_per_ha": OTHER_JOBS_PER_HA}
    return n


def _job_weight(desc: str) -> float:
    for key, w in JOB_ZONE_WEIGHT:
        if key.lower() in desc.lower():
            return w
    return 0.0


def load_sa1_zones(table: Path = OUT / "zones_sa1_2023.csv", raw: Path = RAW) -> list[Zone]:
    from shapely.geometry import shape
    outlines = {}
    if (raw / "population_sa1.geojson").exists():
        for f in _features("population_sa1", raw):
            g = shape(f["geometry"]).simplify(10)
            poly = max(getattr(g, "geoms", [g]), key=lambda q: q.area)
            outlines[f["properties"]["SA12023_V1_00"]] = [[round(x, 1), round(y, 1)] for x, y in poly.exterior.coords]
    zones = []
    with open(table, encoding="utf-8") as fh:
        for k, r in enumerate(csv.DictReader(fh)):
            pop, jobs = float(r["population"]), float(r["jobs"])
            zones.append(Zone(k, f"{r['sa2_name']} ({r['code']})", float(r["x"]), float(r["y"]),
                              max(float(r["area_km2"]), 1e-4) * 1e6, population=pop, jobs=jobs,
                              land_use="commercial" if jobs > pop else "residential",
                              source="Stats NZ Census 2023 SA1 population; SA2 employees (Business Demography 2023) "
                                     "split by District Plan business/industrial land",
                              code=r["code"], geom=outlines.get(r["code"]), max_density_pph=250.0))
    return zones


NZTA_SITES_URL = ("https://services.arcgis.com/CXBb7LAjgIIdcsPt/arcgis/rest/services/"
                  "Assets_SHTrafficMonitoringSites/FeatureServer/0")


def load_nzta_counts(raw: Path = RAW, target_year_offset: int = 3) -> list[dict]:
    """NZTA state highway traffic monitoring sites near Hamilton (AADT).

    The layer gives AADT for "1 to 5 years ago". With the layer current to 2025,
    `target_year_offset=3` picks the 2023 value to line up with the census and
    council counts, falling back to the nearest other year. Ramps are skipped.
    Inc/Dec are the two directions along the highway; `Both` is two-way.
    """
    p = raw / "nzta_sites.geojson"
    if not p.exists():
        from .arcgis import download_layer
        download_layer(NZTA_SITES_URL, p, where="region LIKE '03%'")
    order = [target_year_offset] + sorted({1, 2, 3, 4, 5} - {target_year_offset},
                                          key=lambda k: abs(k - target_year_offset))
    out = []
    for f in json.loads(p.read_text())["features"]:
        q, g = f["properties"], f.get("geometry")
        if not g or (q.get("lane") or "") == "Ramp":
            continue
        adt, used = None, None
        for k in order:
            v = q.get(f"aadt{k}yearago" if k == 1 else f"aadt{k}yearsago")
            if v:
                adt, used = float(v), 2026 - k
                break
        if not adt:
            continue
        x, y = g["coordinates"][:2]
        out.append({"site": f"NZTA {q.get('siteref')}", "road": f"State Highway {q.get('sh')}",
                    "where": q.get("description") or "", "direction": {"Both": "Both"}.get(q.get("lane"), q.get("lane") or ""),
                    "adt": adt, "year": used, "x": float(x), "y": float(y), "type": "NZTA", "sh": q.get("sh")})
    return out


def nzta_two_way(sites: list[dict], pair_m: float = 300.0, dedupe_m: float = 100.0) -> list[dict]:
    """Two-way AADT per location: Inc and Dec sites on the same highway are paired and summed."""
    both = [dict(s) for s in sites if s["direction"] == "Both"]
    inc = [s for s in sites if s["direction"] == "Inc"]
    dec = [s for s in sites if s["direction"] == "Dec"]
    used = set()
    for s in inc:
        best = None
        for k, d in enumerate(dec):
            dd = math.dist((s["x"], s["y"]), (d["x"], d["y"]))
            if k not in used and d["sh"] == s["sh"] and dd <= pair_m and (best is None or dd < best[0]):
                best = (dd, k)
        if best:
            used.add(best[1]); d = dec[best[1]]
            # identical Inc and Dec values are a two-way figure repeated, not two halves
            adt = s["adt"] if s["adt"] == d["adt"] else s["adt"] + d["adt"]
            both.append({**s, "site": f"{s['site']}+{d['site'].split()[-1]}", "direction": "Both",
                         "adt": adt, "x": (s["x"] + d["x"]) / 2, "y": (s["y"] + d["y"]) / 2})
    out: list[dict] = []
    for s in sorted(both, key=lambda s: (-s["year"], s["site"])):   # newest first wins duplicates
        if not any(o["sh"] == s["sh"] and math.dist((o["x"], o["y"]), (s["x"], s["y"])) < dedupe_m for o in out):
            out.append(s)
    return out


def snap_to_roads(net: Network, counts: list[dict], kinds=("trunk", "motorway"), max_m: float = 30.0) -> list[dict]:
    """Give each count the name of the nearest council road of the given kinds (state highways
    carry local names such as "Ohaupo Road" in council data). Counts with no such road are dropped."""
    segs = [(r, np.array(a), np.array(b)) for r in net.roads.values() if r.kind in kinds and r.geom
            for a, b in zip(r.geom[:-1], r.geom[1:])]
    A = np.array([s[1] for s in segs]); B = np.array([s[2] for s in segs])
    AB = B - A; L2 = np.maximum((AB ** 2).sum(1), 1e-9)
    out = []
    for c in counts:
        p = np.array([c["x"], c["y"]])
        t = np.clip(((p - A) * AB).sum(1) / L2, 0, 1)
        d = np.hypot(*(A + AB * t[:, None] - p).T)
        k = int(d.argmin())
        if d[k] <= max_m:
            out.append({**c, "road": segs[k][0].name or c["road"], "sh_road": c["road"]})
    return out


NZTA_PEAK = OUT / "nzta" / "tms_waikato_weekday_2023_24.csv"


def load_nzta_peak(raw: Path = RAW, path: Path = NZTA_PEAK, min_days: int = 3) -> list[dict]:
    """Measured weekday 8-9am flows by direction at NZTA state highway sites.

    From NZTA's quarter-hourly TMS data (CC BY 4.0, Tue-Thu in May 2023, Aug 2023
    and Mar 2024; see data/hamilton/README.md). Each record is one direction;
    `direction` is "deg:<heading>" (direction of travel, degrees anticlockwise
    from east), found from the neighbouring NZTA sites on the same highway.
    """
    if not Path(path).exists():
        return []
    sites = {}
    by_sh = defaultdict(list)
    for f in json.loads((raw / "nzta_sites.geojson").read_text())["features"]:
        q, g = f["properties"], f.get("geometry")
        if not g:
            continue
        x, y = g["coordinates"][:2]
        rec = (float(q.get("rs") or 0), float(q.get("rp") or 0), float(x), float(y))
        sites[q["siteref"]] = (q, rec)
        by_sh[q.get("sh")].append(rec)
    for v in by_sh.values():
        v.sort()

    def heading_up(sh, rec):
        """Heading of travel towards increasing route position at this site."""
        line = by_sh[sh]
        k = line.index(rec)
        # nearest sites behind and ahead at least 500 m away (a divided road's other
        # carriageway is counted at a site a few metres off)
        a = next((q for q in reversed(line[:k]) if math.dist(q[2:], rec[2:]) > 500), rec)
        b = next((q for q in line[k + 1:] if math.dist(q[2:], rec[2:]) > 500), rec)
        if a == b or math.dist(a[2:], b[2:]) > 20000:
            return None
        return math.degrees(math.atan2(b[3] - a[3], b[2] - a[2])) % 360

    out = []
    with open(path, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            ref = r["site_reference"]
            if ref not in sites or int(r["days"]) < min_days or float(r["am_8_9"]) <= 0:
                continue
            q, rec = sites[ref]
            if (q.get("lane") or "") == "Ramp":
                continue
            up = heading_up(q.get("sh"), rec)
            if up is None:
                continue
            d = ref[3] if ref[3] in "12" else r["flow_direction"]
            h = up if d == "1" else (up + 180) % 360
            out.append({"site": f"NZTA {ref} d{d}", "road": f"State Highway {q.get('sh')}", "where": q.get("description") or "",
                        "direction": f"deg:{h:.0f}", "adt": float(r["weekday_daily"]), "peak_vph": float(r["am_8_9"]),
                        "year": 2023, "x": rec[2], "y": rec[3], "type": "NZTA hourly", "sh": q.get("sh"), "ref": ref})
    return out


def two_way_counts(counts: list[dict], pair_m: float = 80.0) -> list[dict]:
    """Daily counts as two-way totals.

    Over a whole day each direction carries about half the traffic, so a daily
    count per direction says nothing about which way the morning peak runs.
    Converting it to a peak hour in one direction would invent a 50/50 split.
    Directions counted at the same place are added together; a lone direction
    is doubled.
    """
    out, used = [], set()
    for i, c in enumerate(counts):
        if i in used:
            continue
        if c["direction"] == "Both":
            out.append(c)
            continue
        mates = [j for j, o in enumerate(counts) if j != i and j not in used and o["direction"] not in ("Both", c["direction"])
                 and o["year"] == c["year"] and _same_road(o["road"], c["road"])
                 and math.dist((o["x"], o["y"]), (c["x"], c["y"])) < pair_m]
        if mates:
            j = min(mates, key=lambda j: math.dist((counts[j]["x"], counts[j]["y"]), (c["x"], c["y"])))
            o = counts[j]
            used.update((i, j))
            out.append({**c, "site": f"{c['site']}+{o['site']}", "direction": "Both", "adt": c["adt"] + o["adt"],
                        "where": c["where"], "x": (c["x"] + o["x"]) / 2, "y": (c["y"] + o["y"]) / 2})
        else:
            used.add(i)
            out.append({**c, "direction": "Both", "adt": 2 * c["adt"], "where": c["where"] + " (one direction, doubled)"})
    return out


def load_all_counts(net: Network, raw: Path = RAW, near_council_m: float = 150.0, two_way: bool = True,
                    hourly: bool = True, min_year: int = 2021) -> list[dict]:
    """Council counts plus NZTA state highway sites the council does not already count.

    two_way: compare daily counts as two-way totals (see `two_way_counts`).
    min_year: counts from earlier years are dropped; roads such as the Waikato Expressway
    (opened 2022) have changed traffic since.
    """
    hcc = [c for c in load_counts(raw) if c["year"] >= min_year]
    if two_way:
        hcc = two_way_counts(hcc)
    try:
        nz = snap_to_roads(net, nzta_two_way(load_nzta_counts(raw)))
    except Exception as e:      # NZTA layer unavailable: council counts alone still work
        print(f"NZTA counts not used: {e}")
        return hcc
    nz = [s for s in nz if s["year"] >= min_year and not any(_same_road(h["road"], s["road"]) and
                                   math.dist((h["x"], h["y"]), (s["x"], s["y"])) < near_council_m for h in hcc)]
    # sites with measured peak-hour flows by direction replace their daily counts
    peak = snap_to_roads(net, load_nzta_peak(raw)) if hourly else []
    have = {p["ref"] for p in peak}
    nz = [s for s in nz if not any(r in have for r in s["site"].replace("NZTA ", "").split("+"))]
    return hcc + nz + peak
