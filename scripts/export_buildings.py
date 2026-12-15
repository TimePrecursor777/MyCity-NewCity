#!/usr/bin/env python
"""Add Hamilton buildings with a real storey count or height (OpenStreetMap) to the 3D viewer data.

Usage: python scripts/export_buildings.py [--offline] [--data web/city3d/data.json]

Downloads from Overpass every building in Hamilton City tagged `building:levels` or `height`
and saves them to data/hamilton/osm_buildings.json (commit it), then adds them to data.json.
--offline skips the download and reuses the saved extract.
Run after export_3d.py, which drops the buildings and terrain from data.json.
Buildings (c) OpenStreetMap contributors, ODbL.
"""
import argparse
import datetime
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from pyproj import Transformer
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from redrawn.core.city import City  # noqa: E402

BASE = "data/hamilton/hamilton_2023_baseline.city.json.gz"
RAW = "data/hamilton/osm_buildings.json"
OVERPASS = "https://overpass-api.de/api/interpreter"
QUERY = """[out:json][timeout:180];
area["name"="Hamilton City"]["boundary"="administrative"]->.a;
(way["building"]["building:levels"](area.a);relation["building"]["building:levels"](area.a);
 way["building"]["height"](area.a);relation["building"]["height"](area.a););
out tags geom;
way["building"](area.a);out count;
relation["building"](area.a);out count;"""
M_PER_STOREY = 3.2  # used only when a building has one of the two tags but not the other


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


def download():
    req = urllib.request.Request(OVERPASS, data=urllib.parse.urlencode({"data": QUERY}).encode(),
                                 headers={"User-Agent": "redrawn-city-model/0.1"})
    with urllib.request.urlopen(req, timeout=240) as r:
        reply = json.load(r)
    if reply.get("remark"):  # Overpass reports timeouts here, with partial results
        sys.exit(f"Overpass: {reply['remark']}")
    total = sum(int(e["tags"]["total"]) for e in reply["elements"] if e["type"] == "count")
    found = []
    for el in reply["elements"]:
        if el["type"] == "count":
            continue
        tags = el.get("tags", {})
        keep = {k: tags[k] for k in ("name", "building", "building:levels", "height") if k in tags}
        rings = [[[round(x, 7), round(y, 7)] for x, y in ring] for ring in outlines(el) if len(ring) > 3]
        if rings:
            found.append({"id": f"{el['type']}/{el['id']}", "tags": keep, "rings": rings})
    if not found:
        sys.exit("Overpass returned no buildings; keeping the previous extract")
    found.sort(key=lambda b: b["id"])
    return {"source": "OpenStreetMap via Overpass, (c) OpenStreetMap contributors, ODbL",
            "fetched": datetime.date.today().isoformat(), "all_buildings": total, "buildings": found}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--raw", default=RAW)
    ap.add_argument("--data", default="web/city3d/data.json")
    ap.add_argument("--base", default=BASE)
    a = ap.parse_args()
    if a.offline:
        raw = json.loads(Path(a.raw).read_text(encoding="utf-8"))
    else:
        raw = download()
        # one building per line, so a re-download gives a readable diff
        head = {k: v for k, v in raw.items() if k != "buildings"}
        rows = ",\n".join(json.dumps(b, ensure_ascii=False, separators=(",", ":")) for b in raw["buildings"])
        Path(a.raw).write_text(json.dumps(head)[:-1] + ',"buildings":[\n' + rows + "\n]}\n",
                               encoding="utf-8", newline="\n")

    base = City.load(a.base)
    zs = [z for z in base.zones.values() if z.kind != "external" and z.geom]
    xs = [p[0] for z in zs for p in z.geom]
    ys = [p[1] for z in zs for p in z.geom]
    x0, y0 = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2  # same centre as export_3d.py
    to_map = Transformer.from_crs(4326, 2193, always_xy=True)

    out, skipped = [], 0
    for b in raw["buildings"]:
        levels, height = number(b["tags"].get("building:levels")), number(b["tags"].get("height"))
        if not levels and not height:
            skipped += 1
            continue
        metres = height or levels * M_PER_STOREY
        for ring in b["rings"]:
            pts = list(zip(*to_map.transform([p[0] for p in ring], [p[1] for p in ring])))
            pts = list(Polygon(pts).simplify(0.5).exterior.coords)[:-1]
            item = {"g": [round(c, 1) for p in pts for c in (p[0] - x0, p[1] - y0)],
                    "h": round(metres, 1), "s": levels or max(1, round(metres / M_PER_STOREY)),
                    "k": ("h" if height else "") + ("l" if levels else "")}  # which tags are real
            if b["tags"].get("name"):
                item["n"] = b["tags"]["name"]
            out.append(item)

    d = json.loads(Path(a.data).read_text(encoding="utf-8"))
    d["buildings"] = {"fetched": raw["fetched"], "all": raw["all_buildings"],
                      "known": len(raw["buildings"]) - skipped, "items": out}
    Path(a.data).write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
    print(f"{len(raw['buildings']) - skipped} of {raw['all_buildings']} Hamilton buildings have a usable "
          f"storey count or height ({skipped} unreadable values skipped); {len(out)} outlines written to {a.data}")


if __name__ == "__main__":
    main()
