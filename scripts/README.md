# Helper programs for repetitive tasks

| Script | Use |
|---|---|
| `quick_bench.py` | Fast benchmark of a city with given parameters (compare model variants) |
| `calibrate_run.py` | Calibration run writing results JSON; run detached with `nohup setsid` |
| `wait_for.sh` | Background waiter: returns when a log shows a pattern or the process ends |
| `run_seeds.sh` | Run the rebuild optimiser for several seeds in turn (`scripts/run_seeds.sh "3 4 5 6" 12`); resumable, writes to `runs/` |
| `export_3d.py` | Export Hamilton and an optimiser plan to JSON for the 3D viewer in `web/city3d/` |
| `export_terrain.py` | Add a terrain height grid (AWS terrain tiles) to the 3D viewer data; run after `export_3d.py` |
| `export_buildings.py` | Download all Hamilton building outlines from OpenStreetMap and write `web/city3d/buildings.json` for the 3D viewer, estimating heights where none are recorded (`--offline` reuses the saved extract) |
| `measure_heights.py` | Measure building heights from the public 2025 LiDAR survey (about 1.2 GB, cached); then run `export_buildings.py --offline` |
| `export_traffic.py` | Simulate a weekday hour by hour (today and a plan) for the viewer's Traffic view; slow (20-30 min), resumable |
| `nzta_tms_extract.py` | Rebuild the NZTA weekday peak-hour table from the 1.7 GB quarter-hourly zip |

Rules: run heavy jobs one at a time (parallel runs exhausted memory once); add a script here whenever a task is done more than twice.
