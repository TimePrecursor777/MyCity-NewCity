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
| Traffic from outside | Gateways | Main roads leaving the area become "gateway" zones. They are sized from the nearest traffic count on the same road where there is one, otherwise from a default for the road type. |

Lane counts are not published, so they are assumed from road class (major arterials 2 each way, other urban roads 1).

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

Six parameters are fitted, each with a physical meaning:

| Parameter | Meaning |
|---|---|
| trips | Car trips per resident in the morning peak hour |
| beta | How quickly people prefer nearer destinations |
| ext | Scale on traffic entering from outside the city |
| speed | Real free-flow speed as a share of the posted limit |
| art_cap | Scale on arterial capacity per lane |
| signal | Average delay at a signalised intersection (seconds) |

Results are in `data/hamilton/benchmark/` and in the Scores and Help panels of the app.

## Known limits (and what fixes them)

- **Lane counts are assumed.** Next step: lane data from OpenStreetMap or council
  RAMM data.
- **Intersections other than signals** (roundabouts, give-ways) have no
  explicit delay yet. Hamilton has many roundabouts.
- **One car mode only.** Buses, walking and cycling are not separate choices
  yet, so the model can't yet show what happens when people switch modes.
- **Gateway volumes for state highways** use defaults, because NZTA counts are
  not loaded yet. NZTA's open traffic monitoring data is the next data source.
- **Daily-to-peak conversion** uses one city-wide factor. Some roads peak
  harder than others.
