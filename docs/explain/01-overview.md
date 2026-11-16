# What Redrawn does

Redrawn is a city model and optimiser. It answers one question over and over:
**"If we changed this, would the city work better, and why?"**

It works in four layers. Each one is a separate module you can swap out.

1. **Data.** Where things are: roads (from OpenStreetMap), and where people live
   and work (from Stats NZ census areas, or an estimate).
2. **Demand.** Where people want to go. Every zone sends trips to every other
   zone, more to places with lots of jobs, fewer to places far away.
3. **Simulation.** How those trips play out on the roads. Drivers pick the
   quickest route, roads fill up and slow down, and drivers adjust until nobody
   can find a faster route. This is called *traffic equilibrium*. The time
   simulator repeats this hour by hour through a day, with roadworks switched
   on and off.
4. **Optimisation.** Try a change (add a lane, close a street, plan more homes
   near jobs), re-run the whole model, keep it if the city scores better. Repeat
   hundreds or thousands of times.

## Scale: from one road to a whole suburb

| Scale        | What the optimiser can change                     |
|--------------|---------------------------------------------------|
| Single road  | Lanes, speed limit, open or close to cars         |
| Street grid  | Add missing links between nearby streets          |
| Suburb       | Where new homes and jobs go, within density caps  |

More levers (bus lanes, rapid transit, intersections, land-use types) are on the
roadmap and plug into the same system.

## Accuracy first

The methods are the ones professional transport planners use: the gravity
model for demand, Wardrop user equilibrium with the BPR delay function for
traffic, and the Nilsson power model for crash risk. The traffic solver runs
until the *relative gap* is below 0.0001 (0.01%), which is the usual planning
standard.

Absolute numbers are only as good as the input data and calibration. Compare
designs against each other; do not quote a single number as a forecast until
the model has been checked against real Hamilton traffic counts. See
"Where the data comes from".

## Why it explains itself

Every change the optimiser keeps is logged with its effect on each measure, and
at the end each surviving change is tested on its own: *"Without this change the
score would be 0.07 worse."* Nothing in the final plan is there by accident.
