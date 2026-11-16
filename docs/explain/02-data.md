# Where the data comes from

## Roads: OpenStreetMap

Roads come from OpenStreetMap (OSM), a free map built by volunteers. Hamilton's
roads are well mapped. For each road we read:

- **Type** (`highway=primary`, `residential`, ...) mapped to motorway, trunk,
  arterial, collector, local or path
- **Lanes** (`lanes=4` on a two-way road means 2 each way)
- **Speed limit** (`maxspeed`)
- **One-way** (`oneway=yes`)

When a tag is missing, NZ defaults for that road type are used (for example a
local street is 1 lane each way at 40–50 km/h). Every road keeps its OSM way id,
so you can look it up at openstreetmap.org/way/ID.

Coordinates are converted to **NZTM2000** (EPSG:2193), New Zealand's official
map grid, which measures in metres.

## People and jobs: zones

A *zone* is an area of the city with a number of residents and jobs. For real
results, use **Stats NZ Statistical Area 2 (SA2)** areas. Hamilton has around 60
of them. You need, per SA2:

- usual resident population (Census)
- employee count (Stats NZ Business Demography statistics)
- centroid latitude and longitude, and area

Save them as a CSV with columns `name, lat, lon, area_km2, population, jobs`
and load it when importing. See `docs/DATA.md` for step-by-step instructions.

Without that file, Redrawn **estimates** zones on a 1 km grid: residents follow
local-street length and jobs follow main-road length. The app marks these
zones as estimates. They are good enough to try the tool but not to trust
the numbers.

## Capacity and cost assumptions

| Road type  | Capacity per lane (veh/h) | Default speed |
|------------|--------------------------:|--------------:|
| Motorway   | 2,000                     | 100 km/h      |
| Trunk      | 1,600                     | 80 km/h       |
| Arterial   | 1,000                     | 50 km/h       |
| Collector  | 800                       | 50 km/h       |
| Local      | 600                       | 40 km/h       |

Urban capacities are lower than open-road figures because of intersections.
These and all costs (for example $6M per new lane-km) are planning-level
assumptions, set in `redrawn/core/network.py` and `redrawn/core/changes.py`.

## Calibration (to do before trusting absolute numbers)

1. Compare modelled peak flows with NZTA / Hamilton City Council traffic counts.
2. Adjust trip rate, car share and the distance-decay factor until modelled
   flows match counts within about 15% on major roads (a common target in
   transport modelling guidance).
3. Check modelled travel times against real journey times.
