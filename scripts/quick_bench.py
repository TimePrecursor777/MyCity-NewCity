"""Quick benchmark (gap 1e-3) of a city with calibration params.
Usage: PYTHONPATH=. python scripts/quick_bench.py CITY.json.gz PARAMS.json OUT_DIR ['{"override":1}']
Prints the summary markdown; writes counts.csv etc. to OUT_DIR."""
import json, sys
from redrawn.core.registry import load_builtins; load_builtins()
from redrawn.core.city import City
from redrawn.data import hamilton as H
from redrawn.validate.calibrate import apply_params
from redrawn.validate.benchmark import run_benchmark
from redrawn.sim.model import Evaluator
p = json.load(open(sys.argv[2])); p = p.get("params", p)
if len(sys.argv) > 4: p.update(json.loads(sys.argv[4]))
c, _ = apply_params(City.load(sys.argv[1]), p)
rep = run_benchmark(c, Evaluator.for_city(c, 1e-3).run(c), H.load_all_counts(c.network), H.load_travel_times())
rep.write(sys.argv[3]); print(rep.markdown())
