#!/usr/bin/env python
"""Measure Hamilton building heights from the public 2025 LiDAR survey.

Usage: python scripts/measure_heights.py   (needs rasterio; about 1.2 GB downloaded once to data/cache/)
Then:  python scripts/export_buildings.py --offline

For each outline in data/hamilton/osm_buildings.json.gz, height = surface model (roofs, trees)
minus ground model, over the 1 m pixels inside the outline shrunk by 1 m. The median is kept,
which for a pitched roof is about half way up it. Results: data/hamilton/lidar_heights.json.gz.
Elevation data: Land Information New Zealand and Waikato LiDAR partners, CC BY 4.0.
"""
import gzip
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.features import rasterize
from shapely.geometry import Polygon, box
from shapely.strtree import STRtree

BUCKET = "https://nz-elevation.s3.ap-southeast-2.amazonaws.com/"
SURVEY = "waikato/hamilton_2025"
BUILDINGS = "data/hamilton/osm_buildings.json.gz"
OUT = "data/hamilton/lidar_heights.json.gz"
CACHE = Path("data/cache/lidar")  # gitignored


def tiles(model):
    query = urllib.parse.urlencode({"list-type": "2", "prefix": f"{SURVEY}/{model}_1m/2193/"})
    with urllib.request.urlopen(f"{BUCKET}?{query}", timeout=60) as r:
        names = re.findall(r"<Key>[^<]+/([^/<]+\.tiff)</Key>", r.read().decode())
    if not names:
        sys.exit(f"no {model} tiles listed under {SURVEY}")
    return names


def fetch(model, name):
    path = CACHE / f"{model}_{name}"
    if not path.exists():
        print(f"downloading {model} {name}", flush=True)
        part = path.with_suffix(".part")
        urllib.request.urlretrieve(f"{BUCKET}{SURVEY}/{model}_1m/2193/{name}", part)
        part.replace(path)
    return path


def main():
    with gzip.open(BUILDINGS, "rt", encoding="utf-8") as f:
        buildings = json.load(f)["buildings"]
    to_map = Transformer.from_crs(4326, 2193, always_xy=True)
    keys, shapes = [], []
    for b in buildings:
        for n, ring in enumerate(b["rings"]):
            poly = Polygon(zip(*to_map.transform([p[0] for p in ring], [p[1] for p in ring]))).buffer(0)
            if poly.area < 1:
                continue
            core = poly.buffer(-1.0)  # stay off the walls, where pixels mix roof and ground
            keys.append(f"{b['id']}#{n}")
            shapes.append(core if core.area >= 4 else poly)
    index = STRtree(shapes)

    CACHE.mkdir(parents=True, exist_ok=True)
    ids, values = [], []
    for name in sorted(set(tiles("dsm")) & set(tiles("dem"))):
        with rasterio.open(fetch("dsm", name)) as top, rasterio.open(fetch("dem", name)) as ground:
            if top.transform != ground.transform or top.shape != ground.shape:
                sys.exit(f"{name}: surface and ground grids differ")
            near = index.query(box(*top.bounds))
            if not len(near):
                continue
            labels = rasterize(((shapes[i], int(i) + 1) for i in near), out_shape=top.shape,
                               transform=top.transform, fill=0, dtype="int32")
            s, g = top.read(1), ground.read(1)
            use = (labels > 0) & (s != top.nodata) & (g != ground.nodata)
            ids.append(labels[use] - 1)
            values.append((s[use] - g[use]).astype("float32"))
        print(f"{name}: {len(near)} buildings", flush=True)

    ids, values = np.concatenate(ids), np.concatenate(values)
    order = np.lexsort((values, ids))  # by building, then height, so percentiles are positions
    ids, values = ids[order], values[order]
    found, start, count = np.unique(ids, return_index=True, return_counts=True)
    out = {keys[i]: [round(float(values[s + (n - 1) // 2]), 1), round(float(values[s + (n - 1) * 9 // 10]), 1), int(n)]
           for i, s, n in zip(found, start, count)}  # median, 90th percentile, pixels
    with open(OUT, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as z:
        z.write(json.dumps({"source": "LINZ / Waikato LiDAR 1 m DSM minus DEM, 2025, CC BY 4.0", "heights": out},
                           separators=(",", ":")).encode("utf-8"))
    print(f"{OUT}: {len(out)} of {len(shapes)} outlines measured")


if __name__ == "__main__":
    main()
