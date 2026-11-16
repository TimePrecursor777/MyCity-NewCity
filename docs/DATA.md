# Getting real Hamilton data

## 1. Roads (OpenStreetMap)

The importer downloads Hamilton's roads from the Overpass API automatically:

```bash
python -m redrawn import-osm --out hamilton.city.json.gz
```

If that is blocked or slow, download manually:

1. Go to https://overpass-turbo.eu
2. Paste the query from `OVERPASS_QUERY` in `redrawn/data/osm.py`, replacing
   `{s},{w},{n},{e}` with `-37.865,175.185,-37.700,175.360`
3. Run, then Export → "raw OSM data" (JSON) → save as `hamilton_osm.json`
4. Run `python -m redrawn import-osm --file hamilton_osm.json --out hamilton.city.json.gz`

## 2. Residents and jobs (Stats NZ, SA2 areas)

Create `hamilton_sa2.csv` with these columns:

```
name,lat,lon,area_km2,population,jobs,land_use
Hamilton Central,-37.7870,175.2793,1.35,2400,14500,commercial
Claudelands,-37.7820,175.2950,1.9,3100,2600,residential
...
```

The rows above show the format only. They are not real figures. Use the sources below.

| Column | Source |
|---|---|
| `name`, `lat`, `lon`, `area_km2` | Stats NZ *Statistical Area 2 2023* boundaries (datafinder.stats.govt.nz). Use the centroid, and land area in km². |
| `population` | Census 2023 usually resident population by SA2 (Stats NZ Aotearoa Data Explorer) |
| `jobs` | Business Demography Statistics: employee count by SA2 (Stats NZ) |
| `land_use` (optional) | residential / mixed / commercial / industrial / green / rural. From Hamilton City Council District Plan zones. |

Filter to SA2s whose territorial authority is Hamilton City, plus any
neighbouring ones you want, such as Te Kowhai or Tamahere.

Then import with:

```bash
python -m redrawn import-osm --out hamilton.city.json.gz --zones hamilton_sa2.csv
```

## 3. Calibration data (for trusting absolute numbers)

| Data | Where | Used for |
|---|---|---|
| Traffic counts | NZTA (state highways) and Hamilton City Council count programme | Checking modelled flows |
| Journey-to-work flows | Stats NZ Census commuter-flow data | Checking the gravity model |
| Crash data | NZTA Crash Analysis System (CAS) open data | Calibrating the safety measure |
| Bus routes and timetables | Waikato Regional Council GTFS feed | Future public transport module |
| Flood hazard | Waikato Regional Council / HCC hazard maps | Future flood-risk measure |
