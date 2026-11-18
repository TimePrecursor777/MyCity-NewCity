"""Run a calibration in the background-friendly way.
Usage: PYTHONPATH=. python scripts/calibrate_run.py CITY.json.gz OUT.json MAX_EVALS ['{"start":"params"}']
Progress lines go to stdout; last line is 'BEST {...} objective'."""
import json, sys
from redrawn.core.registry import load_builtins; load_builtins()
from redrawn.core.city import City
from redrawn.data import hamilton as H
from redrawn.validate.calibrate import calibrate
c = City.load(sys.argv[1])
start = json.loads(sys.argv[4]) if len(sys.argv) > 4 else None
res = calibrate(c, H.load_all_counts(c.network), H.load_travel_times(), max_evals=int(sys.argv[3]),
                start=start, progress=lambda s: print(s, flush=True))
json.dump({"params": res.params, "objective": res.objective, "history": res.history, "seconds": res.seconds},
          open(sys.argv[2], "w"), indent=1)
print("BEST", res.params, res.objective)
