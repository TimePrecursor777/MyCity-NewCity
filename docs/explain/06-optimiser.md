# How the optimiser searches

## Simulated annealing

There are far too many possible cities to check them all, so the optimiser
does a guided search:

1. Pick a random **move**: change a road's lanes, change its speed limit, add a
   short missing link, close a local street, or move some planned homes or jobs
   to another zone.
2. Apply it and **re-run the full model**: demand, traffic equilibrium and
   every measure.
3. If the score improved, keep it. If it got worse, *sometimes* keep it anyway.
   The chance falls as the search goes on (the "temperature" cools). Early on
   this lets the search escape dead ends. By the end only improvements are
   kept.
4. Repeat. At the end, go back to the best city found.

## Bold moves ("rebuild" runs)

With `python -m redrawn optimise city.json.gz --bold`, two further moves are
tried:

- **New arterial road:** a 1-4 km arterial joining two busy-road junctions that
  are a long detour apart today. Costed at about $12M per km.
- **Relocate:** shift 25-50% of a zone's homes or jobs to another zone, within
  its density cap.

For Hamilton, new roads may never cross the Waikato River, streams or lakes. The
outlines come from the council's open Rivers and Lakes layer (CC BY 4.0) and
are stored in the city as `barriers`. Existing bridges are unaffected.

### Scoring a rebuild

A rebuild is judged differently from a traffic fix. `--rebuild` (implies
`--bold`) swaps in weights that reward a compact, mixed city with short trips:

| Score | Meaning | Better |
|---|---|---|
| Average car trip length | Peak-hour vehicle-km per trip | lower |
| Density where people live | People per hectare, as the average resident experiences it | higher |
| Jobs-and-homes mismatch | How far the jobs-to-residents ratio within 2 km is from the city-wide ratio | lower |

They sit alongside the existing scores (walkable jobs, car access, safety, cost,
sprawl). Traffic and car access count for less, and the weights are in
`REBUILD_WEIGHTS` in `redrawn/optimise/objective.py`.

## Tidying up the plan

After the search, every kept change is tested on its own: undo it and
re-score. If the city is no worse without it, it is dropped. What survives is
labelled with its value, for example *"Without this change the score would be
0.07 worse."* Changes that build on a later change, like widening a road that
a later change also touches, cannot be tested alone and are labelled as such.

## Rules it always follows

- Never touches anything marked *protected* (the Expressway, zone connectors).
- Never builds a link across a barrier such as the river.
- Never closes a road if any zone would be cut off.
- Keeps speed limits within NZ practice for the road type (local ≤ 50,
  collector ≤ 60, arterial ≤ 80 km/h).
- Never plans more people in a zone than its density cap.

## Getting good results

- **More attempts = better plans.** 200 attempts is a quick look. Thousands are
  better for real decisions (run it overnight from the command line).
- **Try different random seeds.** If several runs agree on a change, it is
  robust.
- **The result depends on the weights.** A plan that minimises driving time
  looks very different from one that minimises crash risk. That is a value
  judgement for people to make.

## Running faster, and surviving a crash

- `--workers N` scores N candidate changes at the same time (one process each, so use the CPU count). Each round proposes N changes from the current city and keeps the best one that the annealing rule accepts. Results depend on N (rounds are not the same as one-at-a-time steps) but not on timing, so a given seed and N always give the same plan.
- `--checkpoint FILE` saves the search every 10 attempts. If the job dies, run the same command again with `--resume` and it carries on from the last save (same city, seed and attempt count required).
- The prune step also uses `--workers`: removal tests run in batches of changes that touch different roads and zones. If a test says "better without it", the best such change is dropped and the rest of the batch is retested.
- `--gap 1e-2` searches with looser traffic accuracy (about 2x faster). The final plan is then re-scored at full accuracy against a baseline measured the same way, and the output warns if it is no longer an improvement.
