"""Calibrate the model so it reproduces observed traffic.

Fits a handful of physically meaningful parameters:

  trips       internal car trips per resident in the AM peak hour (trip_rate x car_share)
  beta        how quickly trips fall off with travel time (gravity model, per minute)
  ext         scale on gateway (external) traffic
  speed       real free-flow speed as a share of the posted limit on urban roads
              (stands in for intersection and signal delay)
  art_cap     scale on arterial per-lane capacity
  signal      average delay (seconds) for traffic passing through a signalised intersection
  roundabout  average delay (seconds) for traffic passing through a roundabout
  give_way    delay (seconds) for traffic joining from a minor road at an uncontrolled junction
              (equal-class roads pay half)
  through     share of state highway gateway traffic that passes through the city
  reverse     share of the city's peak trips going the "wrong" way (work -> home etc.)

Objective (lower is better), on CALIBRATION count sites only:
  mean of min(GEH, 20)  +  10 x median |travel time error|
The other half of the count sites is kept back to check the result honestly.
"""
from __future__ import annotations

import copy
import json
import math
import time
from dataclasses import dataclass, field

import numpy as np

from ..core.city import City
from ..sim.model import Evaluator
from .benchmark import run_benchmark, match_counts, match_times, geh

PARAMS = {  # name: (start, low, high)
    "trips": (0.25, 0.08, 0.45),
    "beta": (0.068, 0.02, 0.25),
    "ext": (1.6, 0.3, 3.0),
    "speed": (0.78, 0.45, 1.05),
    "art_cap": (0.8, 0.5, 1.8),
    "signal": (11.0, 0.0, 50.0),
    "roundabout": (6.0, 0.0, 30.0),
    "give_way": (4.0, 0.0, 20.0),
    "through": (0.3, 0.0, 0.8),
    "reverse": (0.2, 0.0, 0.5),
}
# Used instead of a pure gravity model when the city carries census commuter flows.
CENSUS_PARAMS = {
    "trips": (0.08, 0.0, 0.3),          # other (non-commute) trips per resident
    "work_peak": (0.3, 0.1, 0.6),       # share of daily car commuters in the peak hour
    "school_peak": (0.6, 0.2, 0.95),
}
URBAN = ("arterial", "collector", "local")


@dataclass
class CalibrationResult:
    params: dict
    objective: float
    history: list = field(default_factory=list)
    seconds: float = 0.0


def demand_kw(p: dict) -> dict:
    kw = {"trip_rate": p["trips"], "car_share": 1.0, "beta": p["beta"]}
    if "through" in p:
        kw["through_share"] = p["through"]
    if "reverse" in p:
        kw["reverse_share"] = p["reverse"]
    if "work_peak" in p:
        kw["work_peak"], kw["school_peak"] = p["work_peak"], p.get("school_peak", 0.6)
    return kw


def params_for(city: City) -> dict:
    """The parameter set to calibrate: with census commuting if the city has it."""
    return {**PARAMS, **CENSUS_PARAMS} if city.meta.get("census") else dict(PARAMS)


def apply_params(base: City, p: dict) -> tuple[City, Evaluator]:
    city = copy.deepcopy(base)
    for r in city.network.roads.values():
        if r.kind in URBAN:
            r.ff_speed_factor = p["speed"]
        if r.kind == "arterial" and r.cap_per_lane:
            r.cap_per_lane = r.cap_per_lane * p["art_cap"]
    for n in city.network.nodes.values():
        if n.control == "signal":
            n.delay_s = p["signal"]
        elif n.control == "roundabout" and "roundabout" in p:
            n.delay_s = p["roundabout"]
        elif n.control == "" and "give_way" in p:
            n.give_way_s = p["give_way"]
    for z in city.zones.values():
        if z.kind == "external":
            z.ext_in *= p["ext"]; z.ext_out *= p["ext"]
    city.network.version += 1
    city.meta["calibration"] = {k: round(v, 4) for k, v in p.items()}
    ev = Evaluator(demand_kw=demand_kw(p), sim_kw={"gap_tol": 1e-3})
    return city, ev


def calibrate(base: City, counts: list[dict], routes: list[dict], max_evals: int = 60,
              start: dict | None = None, progress=print) -> CalibrationResult:
    from scipy.optimize import minimize
    cm, _ = match_counts(base, counts)
    tm, _ = match_times(base, routes)
    P = params_for(base)
    names = list(P)
    lo = np.array([P[n][1] for n in names]); hi = np.array([P[n][2] for n in names])
    x0 = np.array([(start or {}).get(n, P[n][0]) for n in names])

    def to_unit(x):   # optimise in [0,1] per parameter so steps are comparable
        return (x - lo) / (hi - lo)

    def from_unit(u):
        return lo + np.clip(u, 0, 1) * (hi - lo)

    hist = []
    t0 = time.time()

    def f(u):
        p = dict(zip(names, from_unit(u).tolist()))
        city, ev = apply_params(base, p)
        run = ev.run(city)
        rep = run_benchmark(city, run, count_matches=copy.deepcopy(cm), time_matches=tm)
        cal = [m for m in rep.counts if not m.holdout]
        g = np.minimum(geh([m.modelled_vph for m in cal], [m.observed_vph for m in cal]), 20).mean()
        tt = rep.summary.get("times", {}).get("median_abs", 1.0)
        obj = float(g + 10 * tt)
        hist.append({**{k: round(v, 4) for k, v in p.items()}, "objective": round(obj, 4), "mean_geh": round(float(g), 3),
                     "tt_abs": round(float(tt), 4), "geh5_cal": round(rep.summary["calibration"]["geh5"], 4),
                     "geh5_holdout": round(rep.summary["holdout"]["geh5"], 4)})
        progress(f"  eval {len(hist):3d}  obj {obj:7.3f}  GEH<5 cal {hist[-1]['geh5_cal']:.0%} "
                 f"hold {hist[-1]['geh5_holdout']:.0%}  tt|err| {tt:.0%}  " +
                 " ".join(f"{k}={v:.3f}" for k, v in p.items()) + f"  ({time.time()-t0:.0f}s)")
        return obj

    u0 = np.clip(to_unit(x0), 0, 1)
    simplex = [u0]
    for k in range(len(names)):          # first steps of a quarter of each parameter's range
        u = u0.copy()
        u[k] = u[k] + 0.25 if u[k] + 0.25 <= 1 else u[k] - 0.25
        simplex.append(u)
    res = minimize(f, u0, method="Nelder-Mead",
                   options={"maxfev": max_evals, "xatol": 0.005, "fatol": 0.005, "initial_simplex": np.array(simplex)})
    best = min(hist, key=lambda h: h["objective"])
    params = {n: best[n] for n in names}
    return CalibrationResult(params, best["objective"], hist, time.time() - t0)
