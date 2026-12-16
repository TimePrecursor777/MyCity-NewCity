"""Score a plan city against the baseline at full accuracy, with the rebuild objective.

Usage: python scripts/score_plan.py BASELINE.city.json.gz PLAN.city.json.gz [PLAN2 ...]
Lower is better (0 = no better than the baseline). Use it to compare plans that were optimised from
different starting cities, e.g. a refined consensus plan against single-seed plans.
"""
import sys
from redrawn.core.registry import load_builtins; load_builtins()
from redrawn.core.city import City
from redrawn.optimise.objective import Objective, REBUILD_WEIGHTS
from redrawn.sim.model import Evaluator

base = City.load(sys.argv[1])
ev = Evaluator.for_city(base)
obj = Objective(weights=dict(REBUILD_WEIGHTS))
obj.set_baseline(base, ev)
for p in sys.argv[2:]:
    print(f"{p}: {obj.score(City.load(p), ev, cost_nzd=0.0).total:.3f}", flush=True)
