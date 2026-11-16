# Roadmap

## Done (v0.1)

- City model: roads, zones, undoable and priced changes, plugin registry
- OpenStreetMap importer (NZTM2000, NZ road defaults), zone CSV and estimate fallback
- Doubly-constrained gravity demand
- Static user-equilibrium traffic assignment (Frank–Wolfe, BPR), Numba-accelerated
- Hour-by-hour day simulation with roadworks
- Measures: vehicle hours, job access (car and walk), road upkeep, sprawl,
  density caps, crash risk (Nilsson), fragility
- Simulated annealing optimiser with plain-English reasons and plan pruning
- Desktop app: map layers, inspector, scores, timeline, roadworks, optimiser, help (F1)
- Command line for long runs; tests

## Next, in rough order

1. **Real Hamilton data**: import OSM, build the SA2 zones file, calibrate
   against traffic counts and census commuter flows.
2. **Faster, more exact equilibrium**: bi-conjugate Frank–Wolfe or
   origin-based assignment. Same answer in far fewer iterations.
3. **Public transport and mode choice**: bus and rapid-transit lines from GTFS,
   people choosing between car, bus, walking and cycling. This lets the
   optimiser trade roads for transit.
4. **Microscopic traffic simulation**: individual vehicles, traffic signals and
   queues spilling back between roads, with animated playback. Probably by
   connecting the open-source simulator SUMO as another simulator plugin,
   because it is well validated.
5. **Roadworks planning**: schedule a programme of works across months and let
   the optimiser order them to minimise disruption.
6. **Richer suburb design**: generate street layouts for new areas, land-use
   types and mixes, schools, parks, the 10-minute neighbourhood measure.
7. **Multi-objective search**: show the trade-off curve (for example cost
   versus travel time) instead of one weighted answer.
8. **More measures**: emissions, noise, flood exposure, three-waters cost,
   equity (who gains and who loses).
9. **Parallel evaluation**: try several changes at once on multiple CPU cores.
