# Helper programs for repetitive tasks

| Script | Use |
|---|---|
| `quick_bench.py` | Fast benchmark of a city with given parameters (compare model variants) |
| `calibrate_run.py` | Calibration run writing results JSON; run detached with `nohup setsid` |
| `wait_for.sh` | Background waiter: returns when a log shows a pattern or the process ends |
| `run_seeds.sh` | Run the rebuild optimiser for several seeds in turn (`scripts/run_seeds.sh "3 4 5 6" 12`); resumable, writes to `runs/` |
| `tally_plans.py` | Compare optimiser plans across seeds by zone code and road (`python scripts/tally_plans.py runs/plan_seed*.city.json.gz`) |
| `nzta_tms_extract.py` | Rebuild the NZTA weekday peak-hour table from the 1.7 GB quarter-hourly zip |

Rules: run heavy jobs one at a time (parallel runs exhausted memory once); add a script here whenever a task is done more than twice.
