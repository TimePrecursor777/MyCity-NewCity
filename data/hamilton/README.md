# Hamilton 2023 model data

| File | What it is | Source and licence |
|---|---|---|
| `zones_2023.csv` | 68 Statistical Area 2 (SA2) zones: centroid (NZTM2000), land area, 2023 and 2018 census usually resident population, 2023 employee count | Population: Stats NZ Census 2023 via Hamilton City Council open data. Employees: Stats NZ Business Demography Statistics (February 2023, `ec_count`, Total of all industries). Both CC BY 4.0. |
| `zones_sa1_2023.csv` | About 1,100 Statistical Area 1 (SA1) zones, the ones the model uses: 2023 census population, and jobs split from SA2 totals by District Plan business and industrial land | Stats NZ Census 2023 and Business Demography, HCC District Plan. CC BY 4.0. |
| `osm_hamilton.json.gz` | OpenStreetMap roads for the Hamilton area (Overpass API extract, November 2026): adds roads the council file lacks, lane counts, roundabouts | © OpenStreetMap contributors, Open Database Licence (ODbL) |
| `hamilton_2023_raw.city.json.gz` | The model city built from open data, before calibration | Built by `python -m redrawn hamilton build` |
| `hamilton_2023_baseline.city.json.gz` | The calibrated baseline: "Hamilton today" | Built by `python -m redrawn hamilton calibrate` |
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

Hamilton City Council and Stats NZ data are licensed under Creative Commons
Attribution 4.0 International. Attribution: "Contains data sourced from
Hamilton City Council and Stats NZ, licensed for reuse under CC BY 4.0."

OpenStreetMap data is © OpenStreetMap contributors and available under the
Open Database Licence (ODbL), https://www.openstreetmap.org/copyright. The
`*.city.json.gz` files include data derived from it and are shared under the
same licence.
