"""Command line.

    python -m redrawn ui [city.json.gz]          open the desktop app
    python -m redrawn synth out.city.json.gz     build the synthetic test city
    python -m redrawn import-osm --out hamilton.city.json.gz [--file osm.json] [--zones zones.csv]
    python -m redrawn model city.json.gz         run the model and print scores
    python -m redrawn optimise city.json.gz --iterations 500 --out plan.city.json.gz
    python -m redrawn day city.json.gz [--roadworks ROAD_ID:START:END:CAPACITY ...]

Hamilton, from official open data:
    python -m redrawn hamilton build          download data, build data/hamilton/hamilton_2023_raw.city.json.gz
    python -m redrawn hamilton benchmark [city]   compare a city with traffic counts and travel times
    python -m redrawn hamilton calibrate [--evals 80]   fit parameters, save the calibrated baseline
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

from .core.city import City
from .core.registry import get, load_plugins


def _print_scores(results):
    for n, r in results.items():
        print(f"  {n:16s} {r.value:>14,.2f} {r.unit:10s}  {r.explanation}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="redrawn", description="City layout optimiser")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("ui"); s.add_argument("city", nargs="?")
    s = sub.add_parser("synth"); s.add_argument("out")
    s = sub.add_parser("import-osm"); s.add_argument("--out", required=True)
    s.add_argument("--file", help="Overpass JSON saved earlier; omit to download Hamilton")
    s.add_argument("--zones", help="zones CSV (name,lat,lon,area_km2,population,jobs)")
    s.add_argument("--population", type=float, default=190_000)
    s.add_argument("--jobs", type=float, default=100_000)
    s = sub.add_parser("model"); s.add_argument("city")
    s = sub.add_parser("optimise"); s.add_argument("city"); s.add_argument("--iterations", type=int, default=300)
    s.add_argument("--budget", type=float, default=150, help="NZD millions"); s.add_argument("--seed", type=int, default=1)
    s.add_argument("--weights", help='JSON, e.g. {"vehicle_hours":1,"road_safety":2}')
    s.add_argument("--rebuild", action="store_true", help="score a compact, mixed city with short trips (implies --bold)")
    s.add_argument("--bold", action="store_true", help="also try new arterial roads and large suburb relocations")
    s.add_argument("--workers", default="1", help='score this many changes at once (up to the CPU count). "auto" = all cores but a reserve of ~6 '
                   '(REDRAWN_RESERVE), "all" = every core')
    s.add_argument("--checkpoint", help="save progress here every 10 attempts so a crash loses little")
    s.add_argument("--resume", action="store_true", help="carry on from --checkpoint if it exists")
    s.add_argument("--gap", type=float, default=1e-3,
                   help="traffic accuracy while searching (looser = faster; 1e-2 is ~2x faster). "
                        "The final plan is always re-checked at full accuracy when this is above 1e-3")
    s.add_argument("--districts", action="store_true", help="plan whole districts (blocks of about 2 km) instead of single zones; scores a compact, mixed city like --rebuild")
    s.add_argument("--guided", action="store_true", help="like --districts, but job moves and new roads are picked from a ranked shortlist so seeds agree on them")
    s.add_argument("--roads", action="store_true", help="second stage: only guided road moves (start from a --guided plan, same weights), so road changes are not outcompeted by big job moves")
    s.add_argument("--min-gain", type=float, default=0.02, help="a change must improve the score by at least this much at full accuracy to stay in the plan")
    s.add_argument("--out")
    s = sub.add_parser("day"); s.add_argument("city"); s.add_argument("--roadworks", nargs="*", default=[])
    s = sub.add_parser("hamilton"); s.add_argument("step", choices=["build", "benchmark", "calibrate", "capacity"])
    s.add_argument("city", nargs="?"); s.add_argument("--evals", type=int, default=80)
    s.add_argument("--bd-zip", help="Stats NZ business demography zip (downloaded if missing)")
    s.add_argument("--refresh", action="store_true", help="re-download council data")
    for name in ("model", "optimise", "day"):
        sub.choices[name].add_argument("--procs", default=None, help='CPU cores for traffic solves ("auto" = all but a reserve of ~6, "all" = every core; default 1, or REDRAWN_PROCS). '
                                       'With optimise, also the cores used for the baseline and the final full-accuracy check')
    a = p.parse_args(argv)
    from .core import parallel
    if a.cmd in ("model", "optimise", "day"):
        parallel.low_priority()
    parallel.set_procs(getattr(a, "procs", None) or os.environ.get("REDRAWN_PROCS"))
    load_plugins()

    if a.cmd == "ui":
        from .ui.app import main as ui_main
        return ui_main(a.city)
    if a.cmd == "synth":
        c = get("importer", "synthetic")(); c.save(a.out); print(c.totals()); return 0
    if a.cmd == "import-osm":
        c = get("importer", "osm")(path=a.file, zones_csv=a.zones, population=a.population, jobs=a.jobs)
        c.save(a.out); print(c.totals()); return 0

    if a.cmd == "hamilton":
        from .data import hamilton_pipeline
        return hamilton_pipeline.main(a)

    from .sim.model import Evaluator
    city = City.load(a.city)
    if a.cmd == "model":
        from .optimise.objective import Objective
        ev = Evaluator.for_city(city); obj = Objective()
        t = time.time(); res = obj.measure(city, ev)
        run = ev.run(city)
        print(f"{city.name}: {city.totals()}  ({time.time()-t:.1f}s, gap {run.assignment.gap:.1e})")
        _print_scores(res); return 0
    if a.cmd == "optimise":
        from .optimise.objective import Objective, DEFAULT_WEIGHTS, REBUILD_WEIGHTS
        from .optimise.annealing import BOLD_MOVES, DISTRICT_MOVES, GUIDED_MOVES, ROAD_MOVES
        a.guided = a.guided or a.roads
        a.districts = a.districts or a.guided
        a.rebuild = a.rebuild or a.districts
        a.bold = a.bold or a.rebuild
        w = json.loads(a.weights) if a.weights else dict(REBUILD_WEIGHTS if a.rebuild else DEFAULT_WEIGHTS)
        obj = Objective(weights=w, budget_nzd=a.budget * 1e6)
        opt = get("optimiser", "annealing")(iterations=a.iterations, seed=a.seed, min_gain=a.min_gain, moves=ROAD_MOVES if a.roads else GUIDED_MOVES if a.guided else DISTRICT_MOVES if a.districts else (BOLD_MOVES if a.bold else None),
                                                    workers=parallel._parse(a.workers), checkpoint=a.checkpoint, resume=a.resume)

        def prog(i, n, cur, best):
            if i % 10 == 0 or i == n:
                print(f"  attempt {i}/{n}  current {cur:8.3f}  best {best:8.3f}", flush=True)
        res = opt.run(city, obj, Evaluator.for_city(city, a.gap), progress=prog,
                      verify_ev=Evaluator.for_city(city) if a.gap > 1e-3 else None)
        final = res.verified or res.best
        if res.verified:
            print(f"\nSearch score {res.search_best.total:.3f} (loose accuracy, includes solver noise); "
                  f"after pruning and re-checking at full accuracy: {res.verified.total:.3f}"
                  + ("  ** WARNING: not an improvement at full accuracy **" if res.verified.total >= 0 else ""))
        print(f"\nScore {final.total:.3f} (start 0.000), {len(res.kept)} changes, "
              f"${sum(s.cost_nzd for s in res.kept)/1e6:,.1f}M, {res.seconds/60:.1f} min")
        for n, v in final.pct_change.items():
            print(f"  {n:16s} {v:+.2f}%")
        print("\nPlan:")
        for s in res.kept:
            print(f"  - {s.description}\n      {s.reason}")
        if a.out:
            city.save(a.out)
            plan = [dict(description=s.description, reason=s.reason, cost_nzd=s.cost_nzd, marginal=s.marginal,
                         targets=s.change.targets()) for s in res.kept]
            with open(a.out.replace(".city.json.gz", "") + ".plan.json", "w") as f:
                json.dump(dict(seed=a.seed, iterations=a.iterations, gap=a.gap, score=final.total,
                               search_score=res.search_best.total, changes=plan), f, indent=1, default=str)
        return 0
    if a.cmd == "day":
        from .core.changes import Roadworks
        from .sim.clock import DaySimulation
        ev = [Roadworks(road_id=int(r), start_h=float(s), end_h=float(e), capacity_factor=float(c))
              for r, s, e, c in (x.split(":") for x in a.roadworks)]
        day = DaySimulation(Evaluator.for_city(city), ev).run(city)
        for h in day.hours:
            print(f"  {h.hour:02d}:00  traffic {h.od_scale:4.0%}  delay/trip {h.mean_delay_min:5.2f} min  "
                  f"veh·h {h.vehicle_hours:8,.0f}  {'; '.join(h.active_events)}")
        return 0


if __name__ == "__main__":
    sys.exit(main())
