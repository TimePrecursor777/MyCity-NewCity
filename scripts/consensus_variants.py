"""Try several consensus rules on the same seed plans and score each at full accuracy.

Usage: python scripts/consensus_variants.py BASELINE.city.json.gz OUTDIR PLAN1 PLAN2 ... [--jobs N]

Every agreement level (1 .. majority) is tried both ways: changes scaled by the share of plans
that agree, and at the full average of the agreeing plans. Lower score is better. Each plan is
saved as OUTDIR/consensus_k<K>_<share|full>.city.json.gz. Picking the best rule by its score is a
choice made on the same data, so say which rule was used when reporting it.
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from redrawn.core import parallel
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from consensus_plan import combine


def one(job):
    base_path, outdir, plans, k, shrink = job
    from redrawn.core.registry import load_builtins; load_builtins()
    from redrawn.core.city import City
    from redrawn.optimise.objective import Objective, REBUILD_WEIGHTS
    from redrawn.sim.model import Evaluator
    orig, city = City.load(base_path), City.load(base_path)
    combine(city, [City.load(p) for p in plans], k, shrink)
    ev = Evaluator.for_city(orig)
    obj = Objective(weights=dict(REBUILD_WEIGHTS))
    obj.set_baseline(orig, ev)
    name = f"consensus_k{k}_{'share' if shrink else 'full'}"
    city.save(os.path.join(outdir, name + ".city.json.gz"))
    print(f"{name}: {obj.score(city, ev, cost_nzd=0.0).total:.3f}", flush=True)


def main(argv):
    parallel.low_priority()
    jobs = max(1, parallel.auto_count())
    if "--jobs" in argv:
        i = argv.index("--jobs"); jobs = int(argv[i + 1]); argv = argv[:i] + argv[i + 2:]
    base_path, outdir, plans = argv[0], argv[1], argv[2:]
    os.makedirs(outdir, exist_ok=True)
    todo = [(base_path, outdir, plans, k, shrink)
            for k in range(1, len(plans) // 2 + 2) for shrink in (True, False)]
    with Pool(jobs) as pool:
        pool.map(one, todo)


if __name__ == "__main__":
    main(sys.argv[1:])
