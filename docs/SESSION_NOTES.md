# Project notes (for starting a fresh session)

## Purpose
A personal, learning and thought-experiment project: model Hamilton NZ and test how
the city could be rebuilt (roads and suburb layouts). It is not a forecasting tool.
Success = overall traffic is the right size, optimiser plans are stable across seeds,
and each plan explains what changed and why. See `docs/GOALS.md`.

## Working rules (the owner's standing instructions)
- Do not repeat what has already been said. Message the user only for a problem, a question or a permission.
- Notify when long jobs finish. Turn any task done more than twice into a script (`scripts/README.md`).
- Default Sonnet, medium effort; compact the session at 300k tokens.
- Git: any git action is allowed, but batch it (few, grouped commits and pushes). No force-push (use a new branch). Do not commit local memory files (`CLAUDE.md`, `.claude/`).
- Run one heavy job at a time. Tests: `python -m pytest -q`.

## Branches
- `hamilton-calibration` (PR #2): data, calibration, benchmark.
- `rebuild-moves`: bold moves, rebuild scoring, parallel attempts, checkpoints. No PR opened yet.

## Running the optimiser
```
python -m redrawn optimise data/hamilton/hamilton_2023_baseline.city.json.gz \
  --iterations 100 --seed 1 --rebuild --workers N --gap 1e-2 --checkpoint ck.pkl --out plan.city.json.gz
```
- `--workers N` needs Linux/macOS forking. On Windows use WSL2 (Ubuntu); the code raises a clear error otherwise. On the owner's PC (i7-14700, 8 fast + 12 efficiency cores) use `--workers auto` (all cores but ~6, at nice 10; `REDRAWN_RESERVE=N` to leave N free, `REDRAWN_NICE=0` for full priority).
- `--checkpoint FILE` saves every 10 attempts; add `--resume` to continue after a crash (same seed and attempt count).
- `--gap 1e-2` searches with loose traffic accuracy, then re-checks the final plan at full accuracy (prints a warning if it is no longer an improvement).
- One cold traffic solve of Hamilton takes about 113 s (47 iterations of 2.3 s: shortest paths 1 s, trip loading 1.2 s). Costs of changes are negligible.

## Results so far
- Model accuracy plateaued: GEH<5 at about 26-31% of count sites, R² about 0.6. Tried: gravity vs census demand, give-way delay, Ohaupo gateway, dropping old counts. None helped; signal timings (not public) are the next data. Draft information requests are in `docs/council-request-signal-timings.md`.
- Traffic-only scoring: the optimiser finds only about 0.2% improvement (Hamilton is near-optimal for traffic alone).
- `--rebuild` scoring (compact, mixed city, short trips), seed 1: score -2.125, 15 changes, $3.5M. Almost all gain comes from two job moves (533 jobs Te Rapa South to Fitzroy; 167 jobs Frankton Junction to St James), improving jobs-homes balance by 2%. No new arterials or large relocations survived. Saved as `data/hamilton/plan_rebuild_seed1.city.json.gz`.
- Seed 2 (parallel, `--gap 1e-2`) finished its search at about -1.59 before pruning; compare its plan with seed 1 for stability.
- Tried and removed: warm-starting the traffic solve (saved 14-27% but shifted results by up to 0.07%, about the size of the effects measured).

## Ideas not yet done (largest expected gain first)
1. Cheap screening solve before the full solve (most proposals are rejected).
2. Smaller traffic network (merge pass-through nodes, drop dead ends); recalibrate afterwards.
3. Faster trip loading (sort only reachable nodes), identical results.
4. Windows support for `--workers` (spawn instead of fork), or just use WSL2.
5. Open a PR for `rebuild-moves`; show the roadworks/day simulation on Hamilton.

## Environment notes
Cloud container: 4 CPUs, 15 GB, restarts kill background jobs. Overpass API blocked; HCC ArcGIS services reachable; GitHub GraphQL blocked (use `gh api`).
