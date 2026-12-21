# Guided moves (jobs and roads)

Why plans moved homes but rarely jobs or roads: a run tries about 100 edits, but there are thousands of
possible job moves and new roads. Random picks almost never repeat between seeds, so pruning and consensus
keep only the home moves (a district's homes are a small enough menu for seeds to overlap).
A single job move or new road is not weak: probing on 21 Dec (one edit at a time, loose accuracy)
gave job moves -1.2 and +2.4..-6.7, new arterials -0.8 to +0.2, new links -0.9 to 0, home moves about -0.3 to +0.1.

`python -m redrawn optimise BASE --guided ...` (same as `--districts` plus these moves):

* `guided_district`: ranks every district-to-district move of homes or jobs with a cheap estimate (the
  metrics that need no traffic run: density, jobs-and-homes balance, sprawl, limits), then picks from the best 8
  (best most often). The estimate matched the full score within about 0.1 to 1.3 on 5 samples. Ranking takes ~6 s and is redone after each kept change.
* `guided_arterial`, `guided_link`: rank candidate roads by detour saved times how busy both ends are
  (about 20-40 s per ranking, redone when the road network changes), skip any that cross a river or rail line, pick from the best 8.

The traffic model and pruning at full accuracy still decide what stays in the plan.
Not yet measured: whether seeds now agree on jobs and roads. Run `scripts/run_seeds.sh "3 4 5 6" 20 100 --guided` on the PC, then `compare_plans.py`.

## Result of the first 4 guided seeds (3-6, 21 Dec, 100 attempts each)
Jobs: each plan moves 25-30k jobs; per-zone job changes correlate +0.94 to +0.99 between seeds; 3 of 9 distinct job moves are in all 4 plans.
Homes: seeds 4-6 match closely, seed 3 differs (+0.3 to +0.4). Scores -27.8 to -30.5 (not comparable to older runs: far more jobs move).
Roads: **0 road changes accepted in any seed.** Road proposals were made but one change is kept per batch, and each job move gained 1 to 6.7 points while a road gained about 0.6 or less, so roads lost every batch.

Fix: a second, roads-only stage (`--roads`, `scripts/road_stage.sh`) run from each seed's plan, and guided road moves now work down the ranked list without re-proposing the same road.

## Result of the roads-only stage (4 seeds, 60 attempts each, 21 Dec)
Each seed gained only 0.4 to 0.6 points on top of its -28 to -30 plan, with 2-4 road changes kept (almost all new local links, no new arterials; 3 lane/speed changes appeared in one seed each). Link 437-1147/1148 is in all 4 plans (1147 and 1148 are probably neighbouring nodes); 307-7435 is in 2. Cost $3.6M-8.5M per plan. So roads now appear and one repeats, but road effects are small next to moving jobs, so seeds agree on only about one road.
