# Refining the consensus plan (district moves)

Scores are the rebuild objective at full accuracy against the original Hamilton baseline; lower is better, 0 = no change.

| Plan | Score |
|---|---|
| Single seeds 3-8 (district moves) | -11.5, -5.4, -13.7, -6.1, -5.0, -11.2 |
| Old consensus, 3 of 6 plans agree / 4 of 6 | -4.5 / -2.8 |
| One refinement from the -2.8 consensus (17 Dec) | -13.98 |
| Refined seeds 21-24 (started from the -2.8 consensus) | -7.8, -8.7, -15.3, -11.8 |
| Consensus of refined seeds 21-24, 3 of 4 agree (shrunk) | -7.9 |
| Same, all changes averaged in full (any plan) | -12.5 |
| Same with the 17 Dec plan added (5 plans), averaged in full | **-13.3** (saved as `data/hamilton/plan_consensus_refined.city.json.gz`) |

Other rules tried on the 4 refined plans (agreement level / scaling): 1 plan shrunk -9.3, 2 plans shrunk -9.0, 2 plans full -10.2, 3 plans full -7.5.
With the 5th plan: 1 shrunk -10.1, 2 shrunk -9.4, 2 full -11.5, 3 shrunk -7.7, 3 full -7.0.

Result: the refined consensus does not beat the best single refined seed. The best rule (average every change in full) is about as good as the best original seed (-13.6) but still below the best refined seed (-15.3). Choosing the rule by its score is a choice made on the same data.

Agreement across refined seeds: people moved overlap (Jaccard of zones touched) 0.44-0.55; correlation of per-zone people changes +0.24 to +0.70; net per-district correlation +0.26 to +0.66, but only 24-63% of the movement goes the same way. Job moves barely agree (overlap 0.00-0.07; correlation about 0 except seeds 21/23 +0.63 and 22/24 +0.53). Jobs: with 3 of 4 required, none are kept.
Refinement only changed zones (no roads changed).
