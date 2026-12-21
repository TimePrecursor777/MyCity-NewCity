"""Time simulation: step through a day hour by hour.

Each hour, demand is scaled by the hourly travel profile, any events active at
that time (roadworks, closures, special events) are applied, and the network is
re-assigned. This is a quasi-dynamic model: accurate for planning-level
questions such as "what happens to the morning peak if Bridge St is closed for
roadworks", but it does not model queues spilling back between hours.

A microscopic simulator (individual vehicles, signals, queues) is the next step
on the roadmap. It will plug in as another "simulator" without changing this file.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..core import parallel
from ..core.changes import Change, Roadworks
from ..core.city import City
from ..demand.gravity import HOURLY_PROFILE
from .model import Evaluator, ModelRun


@dataclass
class HourResult:
    hour: int
    od_scale: float
    vehicle_hours: float
    vehicle_km: float
    mean_delay_min: float
    road_vc: dict[int, float]
    road_flow: dict[int, float]
    active_events: list[str]
    gap: float


@dataclass
class DayResult:
    hours: list[HourResult] = field(default_factory=list)

    def at(self, hour: int) -> HourResult | None:
        for h in self.hours:
            if h.hour == hour:
                return h
        return None


class DaySimulation:
    def __init__(self, evaluator: Evaluator, events: list[Change] | None = None,
                 hours: range = range(5, 23), peak_hour: int = 8):
        self.ev = evaluator
        self.events = list(events or [])
        self.hours = hours
        self.peak = peak_hour

    def active(self, hour: float) -> list[Change]:
        out = []
        for e in self.events:
            s, t = getattr(e, "start_h", 0.0), getattr(e, "end_h", 24.0)
            if s <= hour < t or s <= hour + 0.5 < t:
                out.append(e)
        return out

    def run(self, city: City, progress=None) -> DayResult:
        # Hold demand at its no-roadworks pattern; people do not move house for a day of roadworks.
        base = self.ev.run(city)
        self.ev.fixed_demand = base.demand
        day = DayResult()
        try:
            # Hours do not depend on each other, so with several cores they run side by side.
            day.hours = parallel.fork_map(_run_hour, list(self.hours), (self, city))
            if progress:
                for k, h in enumerate(self.hours):
                    progress(k + 1, len(self.hours), h)
        finally:
            self.ev.fixed_demand = None
        return day

    def _hour(self, city: City, h: int) -> "HourResult":
        scale = float(HOURLY_PROFILE[h] / HOURLY_PROFILE[self.peak])
        act = self.active(h)
        for e in act:
            e.apply(city)
        try:
            run = self.ev.run(city, od_scale=scale)
        finally:
            for e in reversed(act):
                e.revert(city)
        return self._summarise(h, scale, run, [e.describe(city) for e in act])

    @staticmethod
    def _summarise(h, scale, run: ModelRun, events) -> HourResult:
        a = run.assignment
        drive = run.cn.drive_ok
        delay = float(np.dot(a.flow[drive], a.time[drive] - run.cn.fft[drive]))
        trips = max(float(run.demand.od.sum() * scale), 1e-9)
        return HourResult(h, scale, a.vehicle_hours, a.vehicle_km, delay / trips / 60.0,
                          run.road_values(a.vc, "max"), run.road_values(a.flow, "sum"), events, a.gap)


def _run_hour(ctx, h: int) -> HourResult:
    sim, city = ctx
    return sim._hour(city, h)
