# How traffic is modelled

## Roads slow down as they fill up

Each road's travel time grows with traffic, using the **BPR function**
(US Bureau of Public Roads, the standard in planning models):

    time = free-flow time × (1 + 0.15 × (volume ÷ capacity)⁴)

At 50% of capacity a road is about 1% slower than empty. At 100% it is 15%
slower. At 120% it is 31% slower. The fourth power means the last few cars
cause most of the delay.

## Everyone takes their quickest route (equilibrium)

Drivers choose the fastest route *given everyone else's choices*. The stable
result, where no driver can save time by switching, is **Wardrop user
equilibrium**. We find it with the **Frank–Wolfe algorithm**:

1. Send everyone on the fastest route on empty roads.
2. Recalculate road times with that traffic.
3. Work out the fastest routes again, and shift some traffic towards them.
4. Repeat until the routes barely change.

"Barely change" is measured by the **relative gap**: how much total travel time
could still be saved by re-routing. We stop below 0.0001 (0.01%). The
optimiser searches with a looser 0.001 for speed, then re-checks the final plan
at full accuracy.

## Zone centroids

Each zone's trips start and end at a point linked to nearby streets by
*connectors*. Trips cannot pass through another zone's centre point. This is a
common modelling bug, prevented here by giving each centre a separate arrival
point.

## Time of day and roadworks

"Simulate a day" runs the equilibrium once per hour from 05:00 to 22:00, with
traffic scaled to that hour. Roadworks reduce a road's capacity (and cap its
speed at 30 km/h) only during their hours. Where people live and work stays
fixed, so the effect you see is pure re-routing and delay.

## Limits

This is a *static* model per hour. It does not track individual cars, traffic
lights or queues that spill back onto other roads. Over-capacity roads (red)
show where that would happen. A microscopic simulator (individual vehicles) is
the next step on the roadmap and will plug in as another simulator.
