# Helper programs for repetitive tasks

| Script | Use |
|---|---|
| `quick_bench.py` | Fast benchmark of a city with given parameters (compare model variants) |
| `calibrate_run.py` | Calibration run writing results JSON; run detached with `nohup setsid` |
| `wait_for.sh` | Background waiter: returns when a log shows a pattern or the process ends |
| `nzta_tms_extract.py` | Rebuild the NZTA weekday peak-hour table from the 1.7 GB quarter-hourly zip |

Rules: run heavy jobs one at a time (parallel runs exhausted memory once); add a script here whenever a task is done more than twice.
