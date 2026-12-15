# Helper programs for repetitive tasks

| Script | Use |
|---|---|
| `quick_bench.py` | Fast benchmark of a city with given parameters (compare model variants) |
| `calibrate_run.py` | Calibration run writing results JSON; run detached with `nohup setsid` |
| `wait_for.sh` | Background waiter: returns when a log shows a pattern or the process ends |
| `run_seeds.sh` | Run the rebuild optimiser for several seeds in turn (`scripts/run_seeds.sh "3 4 5 6" 12`); resumable, writes to `runs/` |
| `compare_plans.py` | Diff optimiser plans from different seeds against the baseline: overlap of zones and roads touched, direction agreement, and whether each logged change has a reason (`scripts/compare_plans.py BASE PLAN1 PLAN2 --logs LOG1 LOG2`) |
| `export_3d.py` | Export Hamilton and an optimiser plan to JSON for the 3D viewer in `web/city3d/` |
| `nzta_tms_extract.py` | Rebuild the NZTA weekday peak-hour table from the 1.7 GB quarter-hourly zip |

Rules: run heavy jobs one at a time (parallel runs exhausted memory once); add a script here whenever a task is done more than twice.
