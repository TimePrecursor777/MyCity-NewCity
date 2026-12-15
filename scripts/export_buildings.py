#!/usr/bin/env python
"""Add every Hamilton building outline (OpenStreetMap) to the 3D viewer.

Usage: python scripts/export_buildings.py [--offline]

Downloads all buildings around Hamilton from Overpass (one request, about 60 MB), keeps those inside
the model's zones, saves them to data/hamilton/osm_buildings.json.gz (commit it), then writes
web/city3d/buildings.json.
--offline skips the download and reuses the saved extract.
Heights: the `building:levels` or `height` tags first, then the LiDAR measurement from
measure_heights.py if there is one, and only then a guess (see estimate()).
Uses the same map centre as export_3d.py. Buildings (c) OpenStreetMap contributors, ODbL.
"""
import argparse
import datetime
import gzip
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from pyproj import Transformer
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import polygonize, transform, unary_union
from shapely.prepared import prep

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from redrawn.core.city import City  # noqa: E402

BASE = "data/hamilton/hamilton_2023_baseline.city.json.gz"
RAW = "data/hamilton/osm_buildings.json.gz"
# Public Overpass servers, tried in turn. The main one is often at capacity (HTTP 502/504).
SERVERS = ["https://maps.mail.ru/osm/tools/overpass/api/interpreter", "https://overpass-api.de/api/interpreter"]
# A plain box query: filtering by the city's boundary on the server timed out, so main() filters by zone.
QUERY = """[out:json][timeout:400][maxsize:536870912];
(way["building"]({box});relation["building"]({box}););
out tags geom;"""
LIDAR = "data/hamilton/lidar_heights.json.gz"  # from measure_heights.py
M_PER_STOREY = 3.2  # used only when a height or storey count is missing
# building types taken to be single storey when nothing is recorded
LOW = {"house", "detached", "residential", "semidetached_house", "bungalow", "garage", "garages", "shed",
       "carport", "roof", "hut", "cabin", "farm_auxiliary", "barn", "greenhouse", "container", "service"}


def number(text):
    """Leading number of an OSM value such as "3", "12.5 m" or "2;3"; None if there is none."""
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*(m\b|metres?\b)?\s*(?:;|$)", text or "")
    return float(m.group(1)) if m else None


def outlines(el):
    """Outer rings [[lon, lat], ...] of an Overpass way or multipolygon relation."""
    if el["type"] == "way":
        return [[[p["lon"], p["lat"]] for p in el["geometry"]]]
    lines = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]])
             for m in el.get("members", []) if m.get("role") != "inner" and len(m.get("geometry", [])) > 1]
    return [[list(c) for c in poly.exterior.coords] for poly in polygonize(unary_union(lines))]


def fetch(box):
    body = urllib.parse.urlencode({"data": QUERY.format(box=box)}).encode()
    for attempt, wait in enumerate((5, 15, 45, 90, 180, None)):
        server = SERVERS[attempt % len(SERVERS)]
        try:
            req = urllib.request.Request(server, data=body, headers={"User-Agent": "redrawn-city-model/0.1"})
            with urllib.request.urlopen(req, timeout=500) as r:
                reply = json.load(r)
            if not reply.get("remark"):  # Overpass reports timeouts here, with partial results
                return reply["elements"]
            error = reply["remark"]
        except (OSError, ValueError) as e:  # ValueError: an HTML error page instead of JSON
            error = str(e)
        if wait is None:
            sys.exit(f"Overpass failed: {error}; keeping the previous extract")
        print(f"{server}: {error}; retrying in {wait} s", flush=True)
        time.sleep(wait)


def download(bounds, city):
    """Buildings whose outline starts inside `city` (a lon/lat shape)."""
    west, south, east, north = bounds
    inside = prep(city)
    found = []
    for el in fetch(f"{south:.5f},{west:.5f},{north:.5f},{east:.5f}"):
        tags = el.get("tags", {})
        keep = {k: tags[k] for k in ("name", "building", "building:levels", "height") if k in tags}
        rings = [[[round(x, 6), round(y, 6)] for x, y in ring] for ring in outlines(el) if len(ring) > 3]
        rings = [r for r in rings if inside.contains(Point(r[0]))]
        if rings:
            found.append({"id": f"{el['type']}/{el['id']}", "tags": keep, "rings": rings})
    if not found:
        sys.exit("Overpass returned no buildings; keeping the previous extract")
    found.sort(key=lambda b: b["id"])
    return {"source": "OpenStreetMap via Overpass, (c) OpenStreetMap contributors, ODbL",
            "fetched": datetime.date.today().isoformat(), "buildings": found}


def estimate(kind, area_m2):
    """Storeys for a building with nothing recorded: houses and sheds 1, others 2.

    Most outlines are only tagged building=yes; small ones (under 300 m2) are taken to be houses.
    """
    return 1 if kind in LOW or (kind == "yes" and area_m2 < 300) else 2


def deltas(pts):
    """Flat decimetre integers: first point absolute, then steps. Keeps the file small."""
    flat, px, py = [], 0, 0
    for x, y in pts:
        ix, iy = round(x * 10), round(y * 10)
        flat += [ix - px, iy - py]
        px, py = ix, iy
    return flat


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--raw", default=RAW)
    ap.add_argument("--out", default="web/city3d/buildings.json")
    ap.add_argument("--base", default=BASE)
    a = ap.parse_args()

    base = City.load(a.base)
    zs = [z for z in base.zones.values() if z.kind != "external" and z.geom]
    xs = [p[0] for z in zs for p in z.geom]
    ys = [p[1] for z in zs for p in z.geom]
    x0, y0 = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2  # same centre as export_3d.py
    to_map = Transformer.from_crs(4326, 2193, always_xy=True)

    if a.offline:
        with gzip.open(a.raw, "rt", encoding="utf-8") as f:
            raw = json.load(f)
    else:
        # the model's zones (with a small margin for gaps such as the river), in lon/lat
        city = unary_union([Polygon(z.geom).buffer(0) for z in zs]).buffer(100)
        to_lonlat = Transformer.from_crs(2193, 4326, always_xy=True)
        city = transform(to_lonlat.transform, city)
        raw = download(city.bounds, city)
        with open(a.raw, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as z:
            z.write(json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    measurements = {}
    if Path(LIDAR).exists():
        with gzip.open(LIDAR, "rt", encoding="utf-8") as f:
            measurements = json.load(f)["heights"]
    known, measured, guessed, unreadable = [], [], [], 0
    for b in raw["buildings"]:
        tags = b["tags"]
        levels, height = number(tags.get("building:levels")), number(tags.get("height"))
        if not levels and not height and ("building:levels" in tags or "height" in tags):
            unreadable += 1
        for n, ring in enumerate(b["rings"]):
            pts = list(zip(*to_map.transform([p[0] for p in ring], [p[1] for p in ring])))
            poly = Polygon(pts).simplify(0.5)
            if poly.is_empty or poly.area < 1:
                continue
            local = [(x - x0, y - y0) for x, y in list(poly.exterior.coords)[:-1]]
            if not levels and not height:
                median = measurements.get(f"{b['id']}#{n}", [0])[0]
                if median >= 2:  # less than that: built or demolished since the survey, or an open structure
                    measured.append([round(median * 10)] + deltas(local))
                    continue
                guessed.append([estimate(tags.get("building", "yes"), poly.area)] + deltas(local))
                continue
            metres = height or levels * M_PER_STOREY
            item = {"g": deltas(local), "h": round(metres, 1), "s": levels or max(1, round(metres / M_PER_STOREY)),
                    "k": ("h" if height else "") + ("l" if levels else "")}  # which tags are real
            if tags.get("name"):
                item["n"] = tags["name"]
            known.append(item)

    Path(a.out).write_text(json.dumps({"fetched": raw["fetched"], "storey": M_PER_STOREY, "known": known,
                                       "measured": measured, "guessed": guessed}, separators=(",", ":")), encoding="utf-8", newline="\n")
    print(f"{a.out}: {Path(a.out).stat().st_size / 1e6:.1f} MB, {len(known)} recorded, {len(measured)} measured and {len(guessed)} "
          f"estimated outlines ({unreadable} unreadable values)")


if __name__ == "__main__":
    main()
