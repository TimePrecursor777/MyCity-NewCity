"""Objective: turn several metrics into one score to minimise.

Each metric is measured relative to the starting city, so a weight of 1.0 means
"a 1% change in this metric is worth 1 point". Lower scores are better.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..core.city import City
from ..core.registry import get
from ..metrics.builtin import MetricResult
from ..sim.model import Evaluator

DEFAULT_WEIGHTS = {
    "vehicle_hours": 1.0,
    "job_access_car": 1.0,
    "job_access_walk": 0.6,
    "network_cost": 0.4,
    "sprawl": 0.3,
    "overcrowding": 5.0,
    "jobs_over_capacity": 5.0,
    "road_safety": 1.0,
}

# For "rebuild the city" runs: favour a compact, mixed city with short trips over small traffic gains.
REBUILD_WEIGHTS = {
    "vehicle_hours": 0.5,
    "trip_length": 1.0,
    "job_access_car": 0.5,
    "job_access_walk": 1.0,
    "compactness": 0.5,
    "balance": 0.8,
    "network_cost": 0.3,
    "sprawl": 0.3,
    "overcrowding": 5.0,
    "jobs_over_capacity": 5.0,
    "road_safety": 0.8,
}


@dataclass
class Score:
    total: float
    pct_change: dict[str, float]
    results: dict[str, MetricResult]
    cost_nzd: float = 0.0
    over_budget: bool = False


@dataclass
class Objective:
    weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    metric_kw: dict[str, dict] = field(default_factory=dict)
    budget_nzd: float = float("inf")
    budget_penalty: float = 100.0
    baseline: dict[str, float] = field(default_factory=dict)

    def __post_init__(self):
        self.metrics = {n: get("metric", n)(**self.metric_kw.get(n, {})) for n in self.weights}

    def measure(self, city: City, ev: Evaluator) -> dict[str, MetricResult]:
        return {n: m.evaluate(city, ev) for n, m in self.metrics.items()}

    def set_baseline(self, city: City, ev: Evaluator) -> Score:
        res = self.measure(city, ev)
        self.baseline = {n: r.value for n, r in res.items()}
        return self.score(city, ev, results=res)

    def score(self, city: City, ev: Evaluator, cost_nzd: float = 0.0, results=None) -> Score:
        res = results or self.measure(city, ev)
        total, pct = 0.0, {}
        for n, r in res.items():
            b = self.baseline.get(n, r.value)
            # metrics whose baseline is ~0 (e.g. overcrowding) are scaled by a sensible unit instead
            denom = abs(b) if abs(b) > 1e-9 else _unit_scale(n)
            p = (r.value - b) / denom * 100
            pct[n] = p
            total += self.weights[n] * (p if r.better == "lower" else -p)
        over = cost_nzd > self.budget_nzd
        if over:
            total += self.budget_penalty * (cost_nzd - self.budget_nzd) / max(self.budget_nzd, 1)
        return Score(total, pct, res, cost_nzd, over)


def _unit_scale(name: str) -> float:
    return {"overcrowding": 1000.0, "jobs_over_capacity": 1000.0}.get(name, 1.0)
