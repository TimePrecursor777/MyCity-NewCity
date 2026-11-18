# Hamilton 2023 model data

| File | What it is | Source and licence |
|---|---|---|
| `zones_2023.csv` | 68 Statistical Area 2 (SA2) zones: centroid (NZTM2000), land area, 2023 and 2018 census usually resident population, 2023 employee count | Population: Stats NZ Census 2023 via Hamilton City Council open data. Employees: Stats NZ Business Demography Statistics (February 2023, `ec_count`, Total of all industries). Both CC BY 4.0. |
| `zones_sa1_2023.csv` | About 1,100 Statistical Area 1 (SA1) zones, the ones the model uses: 2023 census population, and jobs split from SA2 totals by District Plan business and industrial land | Stats NZ Census 2023 and Business Demography, HCC District Plan. CC BY 4.0. |
| `osm_hamilton.json.gz` | OpenStreetMap roads for the Hamilton area (Overpass API extract, November 2026): adds roads the council file lacks, lane counts, roundabouts | © OpenStreetMap contributors, Open Database Licence (ODbL) |
| `census/travel_to_work_sa2_2023.csv`, `census/travel_to_education_sa2_2023.csv` | 2023 Census main means of travel to work / education, home SA2 to destination SA2. Used for real commuting patterns (see `redrawn/demand/census.py`) | Stats NZ (Data Finder tables 121988 and 121971, public copies on ArcGIS Online), CC BY 4.0 |
| `census/sa2_2025_points.csv` | A point inside every SA2 in New Zealand, to send commuters from outside Hamilton to the right gateway | Stats NZ Statistical Area 2 2025 boundaries, CC BY 4.0 |
| `nzta/tms_waikato_weekday_2023_24.csv` | Average Tuesday–Thursday traffic per direction at Waikato state highway sites: daily total and 7–8am, 8–9am hours (May 2023, August 2023, March 2024) | NZTA "TMS historical traffic volumes – quarter-hourly: Feb 2022 to Jan 2025", CC BY 4.0 (attribution: NZ Transport Agency) |
| `hamilton_2023_raw.city.json.gz` | The model city built from open data, before calibration | Built by `python -m redrawn hamilton build` |
| `hamilton_2023_baseline.city.json.gz` | The calibrated baseline: "Hamilton today". Census demand, Ohaupo gateway, river and lake barriers, no junction give-way delay (November 2026 version; the starting city for optimiser runs) | Built by `python -m redrawn hamilton build` then calibrated |
| `calibration_census.json` | The fitted parameters stored in that baseline | |
| `plan_rebuild_seed1.city.json.gz` | Result of `optimise --rebuild --workers 4 --seed 1 --iterations 100` on that baseline (15 changes, score -2.125) | |
| `calibration.json` | Fitted parameters and every calibration evaluation | |
| `benchmark/` | Comparison with traffic counts and travel times, site by site | |

Raw downloads (not committed, re-created by `python -m redrawn hamilton build` into `data/raw/`):

| Layer | Hamilton City Council open data service |
|---|---|
| Roads (class, speed limit) | `Master_Roads` |
| Traffic counts (ADT 2000–2023, 765 sites) | `Hamilton City Traffic Counts` |
| AM peak travel times 2025 (544 links) | `LTP_TrafficLOS` |
| Census 2023 population by SA2 and SA1 | `PopulationCensus2023_SA2`, `PopulationCensus2023_SA1` |
| Signalised intersections (126) | `Traffic_Signal_Site_Location` |
| District Plan zoning | `DistrictPlan_Zoning` |
| City boundary | `CityBoundary` |

Hamilton City Council, Stats NZ and NZTA data are licensed under Creative Commons
Attribution 4.0 International. Attribution: "Contains data sourced from
Hamilton City Council, Stats NZ and the NZ Transport Agency, licensed for reuse
under CC BY 4.0."

OpenStreetMap data is © OpenStreetMap contributors and available under the
Open Database Licence (ODbL), https://www.openstreetmap.org/copyright. The
`*.city.json.gz` files include data derived from it and are shared under the
same licence.
