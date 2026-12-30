# MyCity → NewCity (Redrawn)

![Modelled weekday traffic over central Hamilton at 5 pm, with roads coloured by how full they are](docs/hamilton-traffic-5pm-central.jpg)

*Modelled weekday traffic at 5 pm, for comparing options rather than predicting one road.
Roads and buildings © OpenStreetMap contributors (ODbL). Building heights: LINZ and
Waikato partners (CC BY 4.0).*

A desktop program that models how a city works and searches for better
layouts, from a single road to a whole suburb. It is built for Hamilton
(Kirikiriroa), New Zealand, but works on any city with OpenStreetMap data.

- **Models** where people live and work, where they travel, and how traffic
  settles across the road network (traffic equilibrium, the planning-industry
  standard).
- **Simulates time**: steps hour by hour through a day, with roadworks and
  closures switching on and off.
- **Optimises**: tries thousands of changes (lanes, speed limits, new links,
  closures, where new homes and jobs go) and keeps only those that make the
  city better on the measures you choose.
- **Explains itself**: click any road or zone to see what it does, every
  change in a plan comes with its reason, and **F1** opens a full explanation of
  every method.
- **Modular**: data sources, demand models, simulators, measures, moves and
  optimisers are all plugins. Drop a file in `plugins/` to add one.

![The app after an optimiser run: map of changes, score chart, plan list](docs/screenshot-optimiser.png)

Accuracy comes before speed. The traffic solver runs to a 0.01% relative gap,
and every method is a recognised one, documented in `docs/explain/`.

## Install

Needs Python 3.10 or newer.

```bash
git clone https://github.com/TimePrecursor777/MyCity-NewCity.git
```

```bash
cd MyCity-NewCity
```

```bash
python -m pip install -e ".[fast,dev]"
```

`fast` installs Numba, which makes traffic assignment several times faster.
Everything still works without it.

## Run

Open the app with the built-in test city ("River Town", synthetic):

```bash
python -m redrawn ui
```

Import real Hamilton roads from OpenStreetMap (needs internet; takes a minute
or two the first time, then it's cached):

```bash
python -m redrawn import-osm --out hamilton.city.json.gz
```

```bash
python -m redrawn ui hamilton.city.json.gz
```

Without a zones file, residents and jobs are **estimated** from street
lengths. For real numbers, build a Stats NZ zones CSV (see `docs/DATA.md`) and
add `--zones hamilton_sa2.csv`.

Command-line tools for long runs:

```bash
python -m redrawn model hamilton.city.json.gz
```

```bash
python -m redrawn optimise hamilton.city.json.gz --iterations 2000 --out plan.city.json.gz
```

```bash
python -m redrawn day hamilton.city.json.gz --roadworks 1234:7:18:0.5
```

(roadworks format: `ROAD_ID:START_HOUR:END_HOUR:CAPACITY_LEFT`)

## Tests

```bash
python -m pytest
```

## Layout

| Folder | What's in it |
|---|---|
| `redrawn/core` | City, road network, undoable changes, plugin registry |
| `redrawn/data` | OpenStreetMap importer, zone loaders, synthetic test city |
| `redrawn/demand` | Trip demand (doubly-constrained gravity model) |
| `redrawn/sim` | Traffic equilibrium, model runner, hour-by-hour day simulation |
| `redrawn/metrics` | Measures: travel time, job access, cost, safety, sprawl, resilience |
| `redrawn/optimise` | Objective, moves, simulated annealing with plan pruning |
| `redrawn/ui` | Desktop app (Qt / PySide6) |
| `docs/explain` | Plain-English method pages, shown in the app with F1 |
| `plugins` | Your own modules, loaded automatically |

See `docs/ROADMAP.md` for what comes next.

Road data © OpenStreetMap contributors (ODbL).
