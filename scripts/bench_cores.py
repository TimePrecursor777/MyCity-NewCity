#!/usr/bin/env python
"""Time the Hamilton traffic model on 1 core and on several, and check the answers match.

Usage: python scripts/bench_cores.py [--procs 20] [--city CITY.city.json.gz] [--gap 1e-3] [--day]
Runs the same model once serially and once with --procs cores, prints seconds and the largest
difference in arc flows and zone-to-zone times. --day also times a 18-hour day (hours in parallel).
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np  # noqa: E402

from redrawn.core import parallel  # noqa: E402
from redrawn.core.city import City  # noqa: E402
from redrawn.core.registry import load_builtins  # noqa: E402
from redrawn.sim.clock import DaySimulation  # noqa: E402
from redrawn.sim.model import Evaluator  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--procs", default="auto")
ap.add_argument("--city", default="data/hamilton/hamilton_2023_baseline.city.json.gz")
ap.add_argument("--gap", type=float, default=1e-3)
ap.add_argument("--day", action="store_true")
a = ap.parse_args()
load_builtins()
city = City.load(a.city)


def timed(n):
    parallel.set_procs(n)
    t = time.time()
    run = Evaluator.for_city(city, a.gap).run(city)
    return time.time() - t, run


ts, rs = timed(1)
print(f"1 core: {ts:.1f}s, {rs.assignment.iterations} iterations, gap {rs.assignment.gap:.1e}", flush=True)
tp, rp = timed(a.procs)
print(f"{parallel.get_procs()} cores: {tp:.1f}s  ({ts / tp:.1f}x faster)")
fl = np.abs(rs.assignment.flow - rp.assignment.flow)
print(f"max flow difference {fl.max():.3g} veh/h (largest flow {rs.assignment.flow.max():.0f}); "
      f"iterations {rs.assignment.iterations} vs {rp.assignment.iterations}; "
      f"max car-time difference {np.nanmax(np.abs(np.where(np.isfinite(rs.car_skim_min), rs.car_skim_min - rp.car_skim_min, 0))):.3g} min")
if a.day:
    for n in (1, a.procs):
        parallel.set_procs(n)
        t = time.time()
        d = DaySimulation(Evaluator.for_city(city, a.gap)).run(city)
        print(f"day on {parallel.get_procs()} cores: {time.time() - t:.1f}s, "
              f"vehicle-hours {sum(h.vehicle_hours for h in d.hours):.1f}")
