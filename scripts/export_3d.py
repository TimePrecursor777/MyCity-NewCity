#!/usr/bin/env python
"""Export Hamilton (and optionally one optimiser plan) to compact JSON for the 3D viewer.

Usage: python scripts/export_3d.py [--plan PLAN.city.json.gz --label "text"]... [--out web/city3d/data.json]

--plan and --label can be repeated (label i goes with plan i); the viewer then offers a plan picker.
Each plan is tagged with its file name, so traffic.json (see export_traffic.py) is matched to the right one.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from shapely.geometry import LineString  # noqa: E402

from redrawn.core.city import City  # noqa: E402

BASE = "data/hamilton/hamilton_2023_baseline.city.json.gz"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--plan", action="append", default=[])
    ap.add_argument("--label", action="append", default=[])
    ap.add_argument("--out", default="web/city3d/data.json")
    a = ap.parse_args()
    base = City.load(a.base)
    zs = [z for z in base.zones.values() if z.kind != "external" and z.geom]
    xs = [p[0] for z in zs for p in z.geom]
    ys = [p[1] for z in zs for p in z.geom]
    x0, y0 = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    box = (min(xs) - 300, min(ys) - 300, max(xs) + 300, max(ys) + 300)

    def flat(pts, tol=4.0):
        if len(pts) > 2:
            pts = list(LineString(pts).simplify(tol).coords)
        return [round(c) for p in pts for c in (p[0] - x0, p[1] - y0)]

    def road_pts(net, r):
        return r.geom or [[net.nodes[r.u].x, net.nodes[r.u].y], [net.nodes[r.v].x, net.nodes[r.v].y]]

    def inside(pts):
        x, y = pts[0][0], pts[0][1]
        return box[0] <= x <= box[2] and box[1] <= y <= box[3]

    out = {"zones": [], "roads": {}, "plan": None}
    index = {}
    for i, z in enumerate(zs):
        index[z.id] = i
        out["zones"].append({"n": z.name.split(" (")[0], "c": z.code, "p": round(z.population),
                              "j": round(z.jobs), "a": round(z.area_m2), "g": flat(z.geom, 8.0)})
    for r in base.network.roads.values():
        pts = road_pts(base.network, r)
        if inside(pts):
            out["roads"].setdefault(r.kind, []).append(flat(pts))
    out["plans"] = []
    for n, path in enumerate(a.plan):
        plan = City.load(path)
        zc, new, closed, speed = {}, [], [], []
        for z in zs:
            q = plan.zones.get(z.id)
            if q and (round(q.population) != round(z.population) or round(q.jobs) != round(z.jobs)):
                zc[index[z.id]] = [round(q.population), round(q.jobs)]
        for r in plan.network.roads.values():
            b = base.network.roads.get(r.id)
            if b is None:
                new.append(flat(road_pts(plan.network, r)))
            elif r.speed_kph != b.speed_kph or r.lanes != b.lanes:
                speed.append({"p": flat(road_pts(base.network, b)), "n": r.name or "",
                              "t": f"{b.speed_kph:.0f}→{r.speed_kph:.0f} km/h" if r.speed_kph != b.speed_kph else f"{b.lanes}→{r.lanes} lanes"})
        for rid, b in base.network.roads.items():
            if rid not in plan.network.roads:
                closed.append({"p": flat(road_pts(base.network, b)), "n": b.name or ""})
        label = a.label[n] if n < len(a.label) else Path(path).name.split(".")[0]
        out["plans"].append({"label": label, "tag": Path(path).name.split(".")[0],
                             "zones": zc, "new": new, "closed": closed, "speed": speed})
    out["plan"] = out["plans"][0] if out["plans"] else None
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, separators=(",", ":")))
    print(f"{a.out}: {Path(a.out).stat().st_size/1e6:.2f} MB, {len(out['zones'])} zones, "
          f"{sum(len(v) for v in out['roads'].values())} roads")


if __name__ == "__main__":
    main()
