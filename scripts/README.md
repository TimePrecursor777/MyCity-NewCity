# Helper programs for repetitive tasks

| Script | Use |
|---|---|
| `quick_bench.py` | Fast benchmark of a city with given parameters (compare model variants) |
| `calibrate_run.py` | Calibration run writing results JSON; run detached with `nohup setsid` |
| `wait_for.sh` | Background waiter: returns when a log shows a pattern or the process ends |
| `run_seeds.sh` | Run the rebuild optimiser for several seeds in turn (`scripts/run_seeds.sh "3 4 5 6"`; workers default to "auto": all cores but ~6, low priority; set `REDRAWN_RESERVE` or `REDRAWN_NICE=0` to change); resumable, writes to `runs/` |
| `compare_plans.py` | Diff optimiser plans from different seeds against the baseline: overlap of zones and roads touched, direction agreement, and whether each logged change has a reason (`scripts/compare_plans.py BASE PLAN1 PLAN2 --logs LOG1 LOG2`) |
| `refine_consensus.sh` | Optimise from a consensus plan with several seeds, then combine, score and compare the refined plans (about 30 min per seed) |
| `consensus_variants.py` | Score several consensus rules (agreement level, shrunk or full average) on the same seed plans in one go; run in WSL, about 5 min per rule |
| (optimise `--guided`) | not a script: `scripts/run_seeds.sh "3 4 5 6" 20 100 --guided` runs seeds with guided job and road moves, see `docs/GUIDED_MOVES.md` |
| `road_stage.sh` | Second stage for guided plans: road-only search (`--roads`) from each seed's plan (`scripts/road_stage.sh "3 4 5 6" 12 60 runs/guided`) |
| `export_3d.py` | Export Hamilton and an optimiser plan to JSON for the 3D viewer in `web/city3d/` |
| `export_terrain.py` | Add a terrain height grid (AWS terrain tiles) to the 3D viewer data; run after `export_3d.py` |
| `export_buildings.py` | Download all Hamilton building outlines from OpenStreetMap and write `web/city3d/buildings.json` for the 3D viewer, estimating heights where none are recorded (`--offline` reuses the saved extract) |
| `measure_heights.py` | Measure building heights from the public 2025 LiDAR survey (about 1.2 GB, cached); then run `export_buildings.py --offline` |
| `export_traffic.py` | Simulate a weekday hour by hour (today and one or more plans, `--plan` repeatable, plans already in traffic.json are kept) for the viewer's Traffic view; slow (20-30 min per plan), resumable |
| `consensus_plan.py` | Combine several seeds' plans: keep a zone's change only if a majority of plans agree on its direction, conserve totals, score at full accuracy (`scripts/consensus_plan.py BASE OUT PLAN1 PLAN2 ...`) |
| `score_plan.py` | Score plan cities against the baseline at full accuracy (`scripts/score_plan.py BASE PLAN...`), for plans optimised from different starting cities |
| `update_viewer_plans.sh` | Put several plans (e.g. seed 1 and the consensus plan) into the 3D viewer's plan picker: `scripts/update_viewer_plans.sh "Seed 1=data/hamilton/plan_rebuild_seed1.city.json.gz" "Consensus plan=runs/consensus.city.json.gz"`; traffic for a plan needs `export_traffic.py --plan` |
| `bench_cores.py` | Time the traffic model on 1 core vs many and check the answers match (`--procs auto --day`); cores are chosen with `--procs N` or `REDRAWN_PROCS` on `model`, `optimise`, `day` and `export_traffic.py` |
| `nzta_tms_extract.py` | Rebuild the NZTA weekday peak-hour table from the 1.7 GB quarter-hourly zip |

Rules: run heavy jobs one at a time (parallel runs exhausted memory once); add a script here whenever a task is done more than twice.
