#!/usr/bin/env python
"""Simulate a weekday hour by hour, today and under a plan, and export road traffic to the 3D viewer.

Usage: python scripts/export_traffic.py [--plan PLAN.city.json.gz]...

--plan can be repeated: every plan is simulated and kept under its file-name tag, and plans already in
the output file are kept, so one run can add plans to what the viewer already has.

Slow: one traffic solve per hour per scenario (about 20-30 minutes in all). Each finished
scenario is kept in data/cache/, so a rerun carries on. Writes web/city3d/traffic.json.
Uses the same map centre as export_3d.py. Figures are model estimates, not counts.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from shapely.geometry import LineString  # noqa: E402

from redrawn.core import parallel  # noqa: E402
from redrawn.core.city import City  # noqa: E402
from redrawn.sim.clock import DaySimulation  # noqa: E402
from redrawn.sim.model import Evaluator  # noqa: E402

BASE = "data/hamilton/hamilton_2023_baseline.city.json.gz"
PLAN = "data/hamilton/plan_rebuild_seed1.city.json.gz"
MIN_FLOW = 50  # veh/h: roads that never reach this in any hour are left as plain grey lines
GAP = 1e-3     # same accuracy as the command line default


def simulate(path, x0, y0):
    city = City.load(path)
    day = DaySimulation(Evaluator.for_city(city, GAP)).run(
        city, progress=lambda k, n, h: print(f"  {path}: {h}:00 done ({k}/{n})", flush=True))
    nodes = city.network.nodes
    roads = []
    for rid, road in city.network.roads.items():
        flows = [h.road_flow.get(rid, 0.0) for h in day.hours]
        if max(flows) < MIN_FLOW:
            continue
        pts = road.geom or [[nodes[road.u].x, nodes[road.u].y], [nodes[road.v].x, nodes[road.v].y]]
        if len(pts) > 2:
            pts = list(LineString(pts).simplify(4.0).coords)
        roads.append({"g": [round(c) for p in pts for c in (p[0] - x0, p[1] - y0)], "n": road.name or "",
                      "v": [round(100 * h.road_vc.get(rid, 0.0)) for h in day.hours],  # % of capacity
                      "f": [round(f) for f in flows]})                                 # both directions
    return {"hours": [h.hour for h in day.hours],
            "summary": [{"vh": round(h.vehicle_hours), "delay": round(h.mean_delay_min, 2)} for h in day.hours],
            "roads": roads}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--plan", action="append", default=None)
    ap.add_argument("--out", default="web/city3d/traffic.json")
    ap.add_argument("--procs", default=None, help='CPU cores; hours run side by side ("auto" = all)')
    a = ap.parse_args()
    parallel.set_procs(a.procs)
    base = City.load(a.base)
    zs = [z for z in base.zones.values() if z.kind != "external" and z.geom]
    xs = [p[0] for z in zs for p in z.geom]
    ys = [p[1] for z in zs for p in z.geom]
    x0, y0 = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2

    out = {}
    Path("data/cache").mkdir(parents=True, exist_ok=True)

    def run(path):
        cache = Path("data/cache") / f"traffic_{Path(path).name.split('.')[0]}.json"
        if cache.exists() and cache.stat().st_mtime > Path(path).stat().st_mtime:
            print(f"{path}: reusing {cache}")
            return json.loads(cache.read_text(encoding="utf-8"))
        res = simulate(path, x0, y0)
        cache.write_text(json.dumps(res), encoding="utf-8")
        return res

    prev = {}
    if Path(a.out).exists():
        prev = json.loads(Path(a.out).read_text(encoding="utf-8"))
    out["today"] = run(a.base)
    plans = dict(prev.get("plans") or {})
    if prev.get("plan") and prev.get("planTag"):
        plans.setdefault(prev["planTag"], prev["plan"])      # files from before several plans were kept
    tags = []
    for path in a.plan or [PLAN]:
        tag = Path(path).name.split(".")[0]
        plans[tag] = run(path)
        tags.append(tag)
    out["plans"] = plans
    out["planTag"] = tags[0]          # older viewers read these two
    out["plan"] = plans[tags[0]]
    Path(a.out).write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print(f"{a.out}: {Path(a.out).stat().st_size / 1e6:.1f} MB, {len(out['today']['roads'])} roads today, "
          f"plans with traffic: {', '.join(plans)}")


if __name__ == "__main__":
    main()
