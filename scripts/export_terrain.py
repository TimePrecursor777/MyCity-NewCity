#!/usr/bin/env python
"""Add a terrain height grid (metres) to the 3D viewer data from free AWS terrain tiles.

Usage: python scripts/export_terrain.py [--data web/city3d/data.json] [--step 100] [--zoom 13]
Needs the data.json written by export_3d.py (re-run export_3d.py to drop old terrain).
Heights come from Mapzen/AWS "terrarium" tiles (SRTM/LINZ-derived, about 15 m per pixel).
"""
import argparse
import io
import json
import math
import sys
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image
from pyproj import Transformer

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from redrawn.core.city import City  # noqa: E402

BASE = "data/hamilton/hamilton_2023_baseline.city.json.gz"
URL = "https://elevation-tiles-prod.s3.amazonaws.com/terrarium/{z}/{x}/{y}.png"


def tile(z, x, y):
    with urllib.request.urlopen(URL.format(z=z, x=x, y=y), timeout=60) as r:
        im = np.asarray(Image.open(io.BytesIO(r.read())).convert("RGB"), dtype=float)
    return im[..., 0] * 256 + im[..., 1] + im[..., 2] / 256 - 32768


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="web/city3d/data.json")
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--step", type=int, default=100)
    ap.add_argument("--zoom", type=int, default=13)
    a = ap.parse_args()
    base = City.load(a.base)
    zs = [z for z in base.zones.values() if z.kind != "external" and z.geom]
    xs = [p[0] for z in zs for p in z.geom]
    ys = [p[1] for z in zs for p in z.geom]
    x0, y0 = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2  # same centre as export_3d.py
    gx0, gx1 = min(xs) - 300, max(xs) + 300
    gy0, gy1 = min(ys) - 300, max(ys) + 300
    nx, ny = int((gx1 - gx0) // a.step) + 1, int((gy1 - gy0) // a.step) + 1
    X, Y = np.meshgrid(gx0 + a.step * np.arange(nx), gy0 + a.step * np.arange(ny))
    lon, lat = Transformer.from_crs(2193, 4326, always_xy=True).transform(X, Y)
    n = 2 ** a.zoom
    px = (lon + 180) / 360 * n * 256
    py = (1 - np.log(np.tan(np.radians(lat)) + 1 / np.cos(np.radians(lat))) / math.pi) / 2 * n * 256
    tx, ty = (px // 256).astype(int), (py // 256).astype(int)
    H = np.zeros(X.shape)
    for t in sorted({(int(i), int(j)) for i, j in zip(tx.ravel(), ty.ravel())}):
        img = tile(a.zoom, *t)
        m = (tx == t[0]) & (ty == t[1])
        ix = np.clip((px[m] - t[0] * 256).astype(int), 0, 255)
        iy = np.clip((py[m] - t[1] * 256).astype(int), 0, 255)
        H[m] = img[iy, ix]
    d = json.loads(Path(a.data).read_text())
    d["terrain"] = {"nx": nx, "ny": ny, "step": a.step, "x": round(gx0 - x0), "y": round(gy0 - y0),
                    "h": [int(round(v)) for v in H.ravel()]}  # row 0 = southern edge
    Path(a.data).write_text(json.dumps(d, separators=(",", ":")))
    print(f"terrain {nx}x{ny} at {a.step} m: {H.min():.0f} to {H.max():.0f} m")


if __name__ == "__main__":
    main()
