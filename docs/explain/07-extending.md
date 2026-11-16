# Extending Redrawn

Every part is a plugin registered by kind and name. Drop a `.py` file into the
`plugins/` folder and it loads at start-up, with no core code changes.

| Kind        | Interface                                   | Built-in examples |
|-------------|---------------------------------------------|-------------------|
| `importer`  | function returning a `City`                 | `synthetic`, `osm` |
| `demand`    | `.run(city, cost_min, zone_ids)`            | `gravity` |
| `simulator` | `.run(compiled_net, origins, dests, od)`    | `static_equilibrium` |
| `metric`    | `.evaluate(city, evaluator)` → MetricResult | `vehicle_hours`, `road_safety`, … |
| `move`      | `.propose(city, rng)` → Change or None      | `lanes`, `new_link`, `move_people`, … |
| `change`    | `apply`, `revert`, `cost_nzd`, `describe`   | `set_lanes`, `roadworks`, … |
| `optimiser` | `.run(city, objective, evaluator)`          | `annealing` |

## Example: a noise measure

```python
# plugins/noise.py
from redrawn.core.registry import register
from redrawn.metrics.builtin import Metric, MetricResult

@register("metric", "noise")
class Noise(Metric):
    label, unit, better = "Residents near busy roads", "people", "lower"

    def evaluate(self, city, ev):
        run = ev.run(city)
        flows = run.road_values(run.assignment.flow, "sum")
        # ... count residents in zones touching roads above 1,500 veh/h ...
        return MetricResult("noise", value, self.unit, self.better, "Explanation in plain English")
```

Then give it a weight: `python -m redrawn optimise city.json.gz --weights '{"noise": 1, "vehicle_hours": 1}'`.

## Project layout

    redrawn/core       city, network, changes, plugin registry
    redrawn/data       OpenStreetMap importer, zones, synthetic test city
    redrawn/demand     trip demand (gravity model)
    redrawn/sim        traffic equilibrium, model runner, day/time simulation
    redrawn/metrics    measures of a good city
    redrawn/optimise   objective, moves, simulated annealing
    redrawn/ui         desktop app (Qt)
    docs/explain       these pages (shown in the app with F1)
