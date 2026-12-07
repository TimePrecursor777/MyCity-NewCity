#!/usr/bin/env python
"""Compare optimiser plans across seeds by diffing each plan city against the baseline.

Usage: python scripts/tally_plans.py runs/plan_seed*.city.json.gz [--base BASELINE] [--min-people 10]

Shows, per zone (by SA1 code, not name), how many seeds gained or lost residents or jobs and the
total moved, then how many seeds added a road, closed a road, or changed lanes or speed on the same road.
A change that appears in most seeds is a finding; one that appears once is likely noise.
"""
import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from redrawn.core.city import City

BASE = "data/hamilton/hamilton_2023_baseline.city.json.gz"


def diff(base: City, plan: City, min_people: float, by: str = "code", grid: float = 2000.0):
    zones, acc = {}, defaultdict(float)
    for z in plan.zones.values():
        b = base.zones.get(z.id)
        if b is None or z.kind == "external":
            continue
        for what in ("population", "jobs"):
            d = getattr(z, what) - getattr(b, what)
            if by == "code":
                if abs(d) >= min_people:
                    zones[(z.code or z.id, z.name, what)] = d
            else:
                if by == "name":
                    key = (re.sub(r"\s*\(\d+\)$", "", z.name), "", what)
                else:
                    key = (f"square {int(z.x // grid) * int(grid)},{int(z.y // grid) * int(grid)}", "", what)
                acc[key] += d
    zones.update({k: v for k, v in acc.items() if abs(v) >= min_people})
    roads = {}
    for r in plan.network.roads.values():
        b = base.network.roads.get(r.id)
        if b is None:
            roads[("new road", f"{r.u}-{r.v}")] = r.length_m
        else:
            if r.lanes != b.lanes:
                roads[("lanes", r.name or f"#{r.id}")] = r.lanes - b.lanes
            if r.speed_kph != b.speed_kph:
                roads[("speed", r.name or f"#{r.id}")] = r.speed_kph - b.speed_kph
    for rid, b in base.network.roads.items():
        if rid not in plan.network.roads:
            roads[("closed", b.name or f"#{rid}")] = b.length_m
    return zones, roads


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plans", nargs="+")
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--min-people", type=float, default=10)
    ap.add_argument("--by", choices=["code", "name", "square"], default="code",
                    help="group zone changes by SA1 code (strict), suburb name, or 2 km map square")
    a = ap.parse_args()
    base = City.load(a.base)
    zt, rt = defaultdict(list), defaultdict(list)
    for p in a.plans:
        z, r = diff(base, City.load(p), a.min_people, a.by)
        for k, v in z.items():
            zt[k].append(v)
        for k, v in r.items():
            rt[k].append(v)
    n = len(a.plans)
    print(f"{n} plans compared with {a.base}\n\nZones that changed in more than one plan:")
    for (code, name, what), v in sorted(zt.items(), key=lambda kv: -len(kv[1])):
        if len(v) > 1:
            ups = sum(x > 0 for x in v)
            print(f"  {len(v)}/{n}  {name or code} {what}: {ups} up, {len(v)-ups} down, net {sum(v):+,.0f}")
    print("\nRoad changes seen in more than one plan:")
    seen = False
    for (kind, name), v in sorted(rt.items(), key=lambda kv: -len(kv[1])):
        if len(v) > 1:
            seen = True
            print(f"  {len(v)}/{n}  {kind}: {name}")
    if not seen:
        print("  none")
    print(f"\nChanges seen in one plan only: {sum(len(v) == 1 for v in zt.values())} zone changes, "
          f"{sum(len(v) == 1 for v in rt.values())} road changes")


if __name__ == "__main__":
    main()
