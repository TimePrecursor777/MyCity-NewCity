# Where people want to go (demand)

Before modelling traffic we need to know how many trips go from each zone to
each other zone. This is the *origin–destination matrix*.

## Step 1: how many trips start and end in each zone

- **Trips starting** in a zone = residents × trip rate × car share.
  Defaults: 0.35 trips per resident in the morning peak hour, 82% by car.
- **Trips ending** in a zone = jobs + 25% of residents (shops, schools,
  visits), scaled so starts and ends add up to the same total.

## Step 2: where those trips go (the gravity model)

Like gravity, places pull trips in proportion to their size and pull less the
further away they are:

    trips(i → j)  ∝  starts(i) × ends(j) × e^(−β × travel time)

with β = 0.08 per minute. That means a destination 10 minutes further away
attracts about 55% as many trips, all else equal.

The model is **doubly constrained**: it is balanced (by the Furness method) so
every zone sends exactly its starting trips and receives exactly its ending
trips. This matters for optimisation. If you move homes closer to jobs, people
take shorter trips, but the number of trips does not change.

## Through the day

The morning peak hour is the reference. Other hours are scaled by a typical NZ
urban traffic profile. The 8–9am peak and 4–6pm peak are highest, and overnight
traffic is around 2–5% of the peak.

## What is not modelled yet

Walking, cycling and public transport as choices (mode choice), trip chaining,
freight. These are on the roadmap.
