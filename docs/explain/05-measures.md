# What "better" means (the measures)

The optimiser balances several measures. Each is compared with the starting
city as a percentage, multiplied by its weight, and added up. **A lower score
is better.** The starting city scores 0.

| Measure | What it is | Better | Default weight |
|---|---|---|---|
| Peak-hour vehicle hours | Total time all drivers spend on the road, 8–9am | lower | 1.0 |
| Jobs within 30 min by car | Average for residents, in peak traffic | higher | 1.0 |
| Jobs within 20 min walk | Average for residents | higher | 0.6 |
| Road upkeep per year | Lane-km × $45,000 | lower | 0.4 |
| Average distance from centre | How spread out residents are | lower | 0.3 |
| People above density limits | Residents planned over a zone's cap | lower | 5.0 |
| Deaths & serious injuries | Crash risk from traffic and speed | lower | 1.0 |
| Fragility | Extra delay if the most critical road closes | lower | 0 (slow) |

Change the weights in the Optimiser tab to say what matters to you. For
example, a weight of 2 on crash risk means a 1% safety improvement is worth a
2% cut in driving time.

## Crash risk

Uses the **Nilsson power model** from road-safety research: serious crashes
rise with roughly the cube of speed, deaths with the fourth power. Going from
50 to 60 km/h increases serious-crash risk by about 70%. Motorways count at a
quarter of the risk per km, because they are divided and have no
intersections. The absolute number is a rough estimate. What matters is the
relative change.

## Budget

Every change has an indicative NZD cost: new lanes $6M per lane-km, a new local
road $4M per km, lane removal $0.4M per lane-km, and so on. Going over budget
adds a large penalty to the score.

## Adding your own measure

Write a class in `plugins/` with `@register("metric", "my_measure")`, and it
appears in the app. See "Extending Redrawn".
