# The Hamilton model

"Hamilton today" is built only from official open data. You can rebuild it from scratch with:

    python -m redrawn hamilton build
    python -m redrawn hamilton calibrate

## What goes in

| Part | Source | Detail |
|---|---|---|
| Roads | Hamilton City Council *Master Roads* | About 7,200 road segments within 2.5 km of the city, with the council's road class and posted speed limit. Segments join only where their ends meet, so bridges and overpasses don't become false intersections. Where the council's 2026 road hierarchy rates a road higher than the 2018 file, the 2026 class is used. |
| Traffic signals | HCC signal site list | Signalised intersections are tagged, and traffic entering them gets an average delay. That delay is calibrated. |
| Residents | Stats NZ Census 2023 | Usually resident population for about 1,100 SA1 areas (174,768 people). |
| Jobs | Stats NZ Business Demography 2023 | Employee counts for 68 SA2 areas (106,585 employees). Each SA2's total is split among its SA1s by District Plan business, industrial and central-city land. |
| Traffic from outside | Gateways | Main roads leaving the area become "gateway" zones. They are sized from the nearest traffic count on the same road (council or NZTA) where there is one, otherwise from a default for the road type. |
| Through traffic | Calibrated | A share of the traffic entering on a state highway is passing through to another state highway gateway (for example Auckland to Tauranga on the Waikato Expressway). |
| Newer roads, lanes, roundabouts | OpenStreetMap (`data/hamilton/osm_hamilton.json.gz`) | The council road file predates the Hamilton section of the Waikato Expressway (2022), the Ruakura and Resolution Drive extensions and newer subdivisions. Roads OpenStreetMap has and the council file lacks are added and joined only where OpenStreetMap joins them. OpenStreetMap lane counts replace the assumed ones where recorded, and about 140 roundabouts get a calibrated delay. |
| State highway counts | NZTA traffic monitoring sites | Two-way AADT (paired direction counts), used for gateways and as extra check sites on state highways. |

Where OpenStreetMap does not record lanes, they are assumed from road class (major arterials 2 each way, other urban roads 1).

## How it is checked

Two independent sets of measurements:

1. **620 traffic count sites** (HCC, mostly 2023): daily counts converted to the
   8–9am hour and compared with modelled flows using the GEH statistic.
2. **About 480 measured travel-time routes** (HCC, AM peak 2025): compared with
   the model's quickest route between the same points.

Half of the count sites are **held back** from calibration. If the model does as
well on those as on the sites it was tuned to, it is genuinely reproducing
Hamilton rather than memorising the data.

## Calibration

Up to fifteen parameters are fitted, each with a physical meaning:

| Parameter | Meaning |
|---|---|
| trips | Car trips per resident in the morning peak hour |
| beta | How quickly people prefer nearer destinations |
| ext | Scale on traffic entering from outside the city |
| speed | Real free-flow speed as a share of the posted limit |
| art_cap | Scale on arterial capacity per lane |
| signal | Average delay at a signalised intersection (seconds) |
| roundabout | Average delay entering a roundabout (seconds), charged once per roundabout |
| through | Share of state highway gateway traffic passing through the city |
| give_way | Delay joining from a minor road at an uncontrolled junction (seconds); roads of equal class pay half |
| trips, work_peak, school_peak, reverse | Census-demand versions: other trips per resident, share of daily commuters and students travelling in the peak hour, and the share of trips heading the other way |

Results are in `data/hamilton/benchmark/` and in the Scores and Help panels of the app.

## How good is it today?

Full-accuracy runs (equilibrium gap 1e-4). "Council roads" is the first
calibration; "+ OSM and NZTA" adds the OpenStreetMap roads, lanes and
roundabouts, NZTA state highway counts and through traffic, then recalibrates.

| Check | Before calibration (SA2 zones) | Calibrated, council roads | Calibrated, + OSM and NZTA | Stored baseline, re-run December 2026 | Common target |
|---|---|---|---|---|---|
| Count sites | 620 | 620 | 650 | 519 | |
| Count sites with GEH < 5 | 16% | 26% (held-back 27%) | 26% (held-back 27%) | 30% (held-back 30%) | ≥ 85% |
| R² modelled vs counted | 0.47 | 0.53 | 0.52 | 0.59 (held-back 0.59) | > 0.90 |
| Total modelled ÷ counted | 1.26 | 0.98 | 1.02 | 1.05 (held-back 1.03) | 0.95–1.05 |
| Travel times within ±15% | 16% | 36% | 37% | 35% | ≥ 85% |
| Median travel-time error | −31% | −14% | −13% | −16% | ≈ 0% |

The "Stored baseline, re-run December 2026" column is not directly comparable
with the three before it. It re-runs the committed baseline
(`hamilton_2023_baseline.city.json.gz`, no extra parameters applied) against the
count set the code now builds, which has 519 sites instead of 650 (counts
before 2021 are dropped and NZTA sites are matched differently), and at
equilibrium gap 1e-3 instead of 1e-4. The earlier 650-site figures used a
different count set, so differences between the columns are partly the sites
compared, not the model. By road type on the 519 sites (modelled ÷ counted):
arterial 0.90, collector 1.07, local 0.84, motorway 1.24, trunk 1.43. Trunk and
motorway sites are still over-estimated and local roads under-estimated.

Overall traffic is the right size, and held-back sites score as well as the
ones used for tuning, so the model is not memorising the data. But
road-by-road it is not yet accurate enough for detailed design decisions.

The extra data did not move the headline scores. It did fix one symptom:
arterial capacity no longer has to be squeezed to its limit (×0.61, was ×0.5),
because real lane counts replaced the assumed ones. Signal and roundabout
delay both fitted to 0 s, so the model still has too much delay or too little
capacity somewhere else.

The biggest errors are now on the state highways. The model sends too much
traffic along Cobham Drive (up to 3× the counts) and too little along the
Waikato Expressway (none on the section by the Mangaonua bridge). In other
words, through traffic takes the old SH1 route instead of the Expressway.
That points to how the southern gateways connect to the Expressway, and it is
the next thing to fix.

## What did not help

After the routing fixes (expressway dead ends, OSM speeds, gateways) three
further ideas were tested at equilibrium gap 1e-3. None moved the headline
scores, so the remaining gap is not coming from these:

| Experiment | GEH < 5 | R² |
|---|---|---|
| Gravity demand only | 26-27% | 0.60-0.62 |
| Census commuter flows (Stats NZ 2023 SA2-to-SA2, with `work_peak`, `school_peak`, `reverse` fitted) | 25-28% | 0.61 |
| Give-way delay at uncontrolled junctions (0 s vs 6 s, `give_way`) | 30% vs 31% | 0.59 |
| Ohaupo Road gateway from the NZTA count (14,499/day, was default 12,000) and counts before 2021 dropped | 30% | 0.59 |

The census demand is kept as an option (`use_census`). The census calibration
reached an objective of 12.9 against 13.3 for gravity only. The remaining
errors sit on a few corridors (Cobham Drive, Normandy Avenue, Kahikatea Drive
modelled at 1.4-2.3x the counts). Closing the gap would probably need signal
timings from the council (cycle, green split and phasing by site) or a more
detailed arterial model.

## Known limits (and what fixes them)

- **Lane counts are partly assumed.** OpenStreetMap records lanes on about a
  quarter of roads; the rest use the class default. Council RAMM data would
  fill the gap.
- **Give-way junctions** have one delay for minor-road traffic joining
  (`give_way`); there are no stop-sign or turn-specific penalties. Adding the
  give-way delay changed the scores by about 1 point.
- **One car mode only.** Buses, walking and cycling are not separate choices
  yet, so the model can't yet show what happens when people switch modes.
- **Gateways without a nearby count** (Puketaha Road) still use a default for
  their road type. Ohaupo Road now uses the NZTA SH3 count.
- **Daily-to-peak conversion** uses one city-wide factor. Some roads peak
  harder than others.

## Job capacity

Each SA1 zone has `max_jobs`: the jobs its District Plan zoning could hold. It is hectares of each zone type times an **assumed** jobs per hectare (Central City 300, Town Centre 120, Major Facilities and University 100, Business and Knowledge 80, Industrial, Ruakura and Community Facilities 40, other land 5), never below the jobs a zone has today. Hamilton comes out with room for about 204,000 jobs against 106,600 today. These are planning assumptions, not measurements; edit `JOB_CAPACITY_PER_HA` in `redrawn/data/hamilton.py` and run `python -m redrawn hamilton capacity` to patch a saved city. The optimiser's job moves stop at the limit and the `jobs_over_capacity` metric (weight 5) penalises any excess. Building upward and its cost are still not modelled.
