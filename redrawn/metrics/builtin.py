"""Built-in metrics. Each one scores a city on one thing and explains itself.

A metric returns a `MetricResult` with a value, its unit, which direction is
better, and a plain-English explanation. To add your own, subclass `Metric` in
a file in ./plugins and decorate it with @register("metric", "name").
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..core.changes import COSTS
from ..core.city import City
from ..core.registry import register
from ..sim.model import Evaluator


@dataclass
class MetricResult:
    name: str
    value: float
    unit: str
    better: str              # "lower" | "higher"
    explanation: str
    per_zone: dict[int, float] = field(default_factory=dict)
    per_road: dict[int, float] = field(default_factory=dict)


class Metric:
    label = "metric"
    unit = ""
    better = "lower"
    needs_model = True
    def evaluate(self, city: City, ev: Evaluator) -> MetricResult:
        raise NotImplementedError


@register("metric", "vehicle_hours")
class VehicleHours(Metric):
    label, unit, better = "Peak-hour vehicle hours", "veh·h", "lower"

    def evaluate(self, city, ev):
        run = ev.run(city)
        a = run.assignment
        return MetricResult("vehicle_hours", a.vehicle_hours, self.unit, self.better,
                            f"All drivers together spend {a.vehicle_hours:,.0f} hours on the road in the morning "
                            f"peak hour, driving {a.vehicle_km:,.0f} km. Equilibrium gap {a.gap:.1e} after "
                            f"{a.iterations} iterations.",
                            per_road=run.road_values(a.vc, "max"))


@register("metric", "job_access_car")
class JobAccessCar(Metric):
    label, unit, better = "Jobs within 30 min by car (peak)", "jobs", "higher"

    def __init__(self, minutes: float = 30):
        self.minutes = minutes

    def evaluate(self, city, ev):
        run = ev.run(city)
        return _access(city, run.zone_ids, run.car_skim_min, self.minutes, "job_access_car", self.unit,
                       f"by car in congested peak traffic within {self.minutes:.0f} minutes")


@register("metric", "job_access_walk")
class JobAccessWalk(Metric):
    label, unit, better = "Jobs within 20 min walk", "jobs", "higher"

    def __init__(self, minutes: float = 20):
        self.minutes = minutes

    def evaluate(self, city, ev):
        run = ev.run(city)
        # include own zone: people can walk to jobs in their own neighbourhood
        sk = run.walk_skim_min.copy()
        np.fill_diagonal(sk, 0.0)
        return _access(city, run.zone_ids, sk, self.minutes, "job_access_walk", self.unit,
                       f"on foot within {self.minutes:.0f} minutes")


def _access(city, zone_ids, skim, minutes, name, unit, how):
    jobs = np.array([city.zones[z].jobs for z in zone_ids])
    pop = np.array([city.zones[z].population for z in zone_ids])
    reach = (skim <= minutes) @ jobs
    avg = float(np.dot(reach, pop) / max(pop.sum(), 1))
    share = avg / max(jobs.sum(), 1)
    return MetricResult(name, avg, unit, "higher",
                        f"The average resident can reach {avg:,.0f} jobs ({share:.0%} of all jobs in the city) {how}.",
                        per_zone={z: float(r) for z, r in zip(zone_ids, reach)})


@register("metric", "network_cost")
class NetworkCost(Metric):
    label, unit, better, needs_model = "Road upkeep per year", "NZD/yr", "lower", False

    def __init__(self, per_lane_km: float = 45_000):
        self.per_lane_km = per_lane_km

    def evaluate(self, city, ev):
        lane_km = 0.0
        for r in city.network.roads.values():
            if r.kind in ("connector",) or not r.drive:
                continue
            lane_km += r.lanes * (1 if r.oneway else 2) * r.length_m / 1000
        v = lane_km * self.per_lane_km
        return MetricResult("network_cost", v, self.unit, self.better,
                            f"{lane_km:,.0f} lane-km of road to maintain, about ${v/1e6:,.1f}M a year at "
                            f"${self.per_lane_km:,.0f} per lane-km.")


@register("metric", "sprawl")
class Sprawl(Metric):
    """Population-weighted distance from the city's job-weighted centre."""
    label, unit, better, needs_model = "Average distance from centre", "km", "lower", False

    def evaluate(self, city, ev):
        zs = list(city.zones.values())
        jobs = np.array([z.jobs for z in zs]); pop = np.array([z.population for z in zs])
        xy = np.array([[z.x, z.y] for z in zs])
        cx, cy = (xy * jobs[:, None]).sum(0) / max(jobs.sum(), 1)
        d = np.hypot(xy[:, 0] - cx, xy[:, 1] - cy) / 1000
        v = float(np.dot(d, pop) / max(pop.sum(), 1))
        return MetricResult("sprawl", v, self.unit, self.better,
                            f"The average resident lives {v:.1f} km from the city's centre of employment.",
                            per_zone={z.id: float(di) for z, di in zip(zs, d)})


@register("metric", "trip_length")
class TripLength(Metric):
    """Average length of a peak-hour car trip: shorter when homes, jobs and services are close together."""
    label, unit, better = "Average car trip length", "km", "lower"

    def evaluate(self, city, ev):
        run = ev.run(city)
        a = run.assignment
        trips = float(run.demand.od.sum())
        v = a.vehicle_km / max(trips, 1.0)
        return MetricResult("trip_length", v, self.unit, self.better,
                            f"The average peak-hour car trip is {v:.1f} km ({trips:,.0f} trips). "
                            f"Shorter trips mean homes, jobs and services are closer together.")


@register("metric", "compactness")
class Compactness(Metric):
    """Density the average resident lives in (people per hectare): higher means a more compact city."""
    label, unit, better, needs_model = "Density where people live", "people/ha", "higher", False

    def evaluate(self, city, ev):
        zs = [z for z in city.zones.values() if z.kind != "external" and z.population > 0]
        pop = np.array([z.population for z in zs])
        dens = np.array([z.population / max(z.area_m2 / 10_000, 1e-9) for z in zs])
        v = float(np.dot(pop, dens) / max(pop.sum(), 1))
        return MetricResult("compactness", v, self.unit, self.better,
                            f"The average resident lives at {v:.0f} people per hectare. Higher density means "
                            f"less land used and more things within walking distance.",
                            per_zone={z.id: float(d) for z, d in zip(zs, dens)})


@register("metric", "balance")
class JobsHousingBalance(Metric):
    """How well jobs and homes are mixed within a short distance of each zone (lower mismatch is better)."""
    label, unit, better, needs_model = "Jobs-and-homes mismatch (2 km)", "%", "lower", False

    def __init__(self, radius_m: float = 2000.0):
        self.radius = radius_m

    def evaluate(self, city, ev):
        zs = [z for z in city.zones.values() if z.kind != "external"]
        xy = np.array([[z.x, z.y] for z in zs])
        jobs = np.array([z.jobs for z in zs], float); pop = np.array([z.population for z in zs], float)
        d = np.hypot(xy[:, None, 0] - xy[None, :, 0], xy[:, None, 1] - xy[None, :, 1])
        near = d <= self.radius
        J, P = near @ jobs, near @ pop
        ratio = jobs.sum() / max(pop.sum(), 1)        # the city-wide jobs per resident
        share = P / max(P.sum(), 1)
        # mismatch: how far the local jobs-per-resident is from the city-wide value, weighted by residents
        mism = np.abs(J - ratio * P) / np.maximum(J + ratio * P, 1.0)
        v = float(np.dot(mism, pop) / max(pop.sum(), 1) * 100)
        return MetricResult("balance", v, self.unit, self.better,
                            f"Within {self.radius/1000:.0f} km of the average resident, jobs and homes are "
                            f"{v:.0f}% out of balance with the city as a whole. Lower means more mixed "
                            f"neighbourhoods and shorter trips.",
                            per_zone={z.id: float(m) for z, m in zip(zs, mism)})


@register("metric", "overcrowding")
class Overcrowding(Metric):
    """Penalty for zones above their planned maximum density (a soft constraint)."""
    label, unit, better, needs_model = "People above density limits", "people", "lower", False

    def evaluate(self, city, ev):
        over = {z.id: max(0.0, z.population - z.max_density_pph * z.area_m2 / 10_000) for z in city.zones.values()}
        v = sum(over.values())
        return MetricResult("overcrowding", v, self.unit, self.better,
                            f"{v:,.0f} residents are planned above zones' maximum density." if v else
                            "Every zone is within its maximum planned density.", per_zone=over)


@register("metric", "jobs_over_capacity")
class JobsOverCapacity(Metric):
    """Jobs placed in zones beyond what their zoning can hold (a soft constraint; moves also respect it)."""
    label, unit, better, needs_model = "Jobs above zone capacity", "jobs", "lower", False

    def evaluate(self, city, ev):
        over = {z.id: max(0.0, z.jobs - z.max_jobs) for z in city.zones.values() if z.max_jobs is not None}
        v = sum(over.values())
        return MetricResult("jobs_over_capacity", v, self.unit, self.better,
                            f"{v:,.0f} jobs are planned beyond what their zones can hold." if v else
                            "Every zone is within its job capacity.", per_zone=over)


@register("metric", "resilience")
class Resilience(Metric):
    """How much worse the busiest roads' failure makes things (higher = more fragile)."""
    label, unit, better = "Fragility: worst single road closure", "% extra veh·h", "lower"

    def __init__(self, top_n: int = 5):
        self.top_n = top_n

    def evaluate(self, city, ev):
        base = ev.run(city)
        flows = base.road_values(base.assignment.flow, "sum")
        cand = [r for r, _ in sorted(flows.items(), key=lambda kv: -kv[1])
                if city.network.roads[r].kind != "connector"][: self.top_n]
        worst, worst_road = 0.0, None
        ev.fixed_demand = base.demand
        try:
            for rid in cand:
                old = city.network.update_road(rid, capacity_factor=0.05)
                try:
                    vh = ev.run(city).assignment.vehicle_hours
                finally:
                    city.network.update_road(rid, **old)
                inc = (vh - base.assignment.vehicle_hours) / max(base.assignment.vehicle_hours, 1e-9) * 100
                if inc > worst:
                    worst, worst_road = inc, rid
        finally:
            ev.fixed_demand = None
        name = city.network.roads[worst_road].name if worst_road is not None else ""
        return MetricResult("resilience", worst, self.unit, self.better,
                            f"Closing the most critical road ({name or f'road #{worst_road}'}) adds {worst:.0f}% "
                            f"to peak-hour vehicle hours. Tested the {len(cand)} busiest roads.",
                            per_road={worst_road: worst} if worst_road is not None else {})


@register("metric", "road_safety")
class RoadSafety(Metric):
    """Expected deaths and serious injuries (DSI) per year, relative risk model.

    Uses the Nilsson power model: serious crash risk scales with speed ** 3
    (deaths ~ speed ** 4). Risk per vehicle-km is calibrated so that 50 km/h
    urban roads give `dsi_per_100m_vkt` deaths and serious injuries per
    100 million vehicle-km. Peak-hour flows are expanded to a year with
    `peak_to_annual`. Treat the absolute number as indicative; the relative
    change between designs is what the optimiser uses.
    """
    label, unit, better = "Deaths & serious injuries per year (est.)", "DSI/yr", "lower"

    def __init__(self, dsi_per_100m_vkt: float = 4.0, exponent: float = 3.0, peak_to_annual: float = 3300):
        self.rate, self.exp, self.annual = dsi_per_100m_vkt, exponent, peak_to_annual

    def evaluate(self, city, ev):
        run = ev.run(city)
        cn, a = run.cn, run.assignment
        speeds = {r.id: r.speed_kph for r in city.network.roads.values()}
        kinds = {r.id: r.kind for r in city.network.roads.values()}
        v = np.array([speeds[r] for r in cn.road_id.tolist()])
        # motorways are divided and grade-separated: much lower risk per km
        factor = np.array([0.25 if kinds[r] in ("motorway",) else 0.0 if kinds[r] == "connector" else 1.0
                           for r in cn.road_id.tolist()])
        vkt = a.flow * cn.length / 1000 * self.annual
        risk = vkt * factor * (v / 50.0) ** self.exp * self.rate / 1e8
        total = float(risk[cn.drive_ok].sum())
        per_road: dict[int, float] = {}
        for rid, x in zip(cn.road_id.tolist(), risk.tolist()):
            per_road[rid] = per_road.get(rid, 0.0) + x
        return MetricResult("road_safety", total, self.unit, self.better,
                            f"About {total:.1f} deaths and serious injuries a year from traffic on this network "
                            f"(relative-risk estimate, speed-adjusted).", per_road=per_road)
