"""Run the full transport model on a city, with caching.

Evaluator.run(city) does, in order:
  compile network -> free-flow travel times between zones -> demand (gravity)
  -> traffic assignment (equilibrium) -> congested travel times between zones.

Results are cached against `city.version`, so metrics that need the same model
run share it.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.sparse.csgraph import dijkstra

from ..core import parallel
from ..core.city import City
from ..core.network import CompiledNetwork, WALK_SPEED_MS
from ..core.registry import get
from ..demand.gravity import DemandResult
from .assignment import AssignmentResult


@dataclass
class ModelRun:
    cn: CompiledNetwork
    zone_ids: list[int]
    origins: np.ndarray
    dests: np.ndarray
    ff_skim_min: np.ndarray      # free-flow car time, minutes, zone x zone
    demand: DemandResult
    assignment: AssignmentResult
    car_skim_min: np.ndarray     # congested car time
    walk_skim_min: np.ndarray    # walking time on walkable links

    def road_values(self, arc_values: np.ndarray, how="max") -> dict[int, float]:
        """Collapse per-arc values (two directions) to one value per road."""
        out: dict[int, float] = {}
        for rid, v in zip(self.cn.road_id.tolist(), arc_values.tolist()):
            if how == "sum":
                out[rid] = out.get(rid, 0.0) + v
            else:
                out[rid] = max(out.get(rid, -np.inf), v)
        return out


class Evaluator:
    def __init__(self, demand: str = "gravity", simulator: str = "static_equilibrium",
                 demand_kw: dict | None = None, sim_kw: dict | None = None, demand_scale: float = 1.0):
        self.demand = get("demand", demand)(**(demand_kw or {}))
        self.sim = get("simulator", simulator)(**(sim_kw or {}))
        self.demand_scale = demand_scale
        self._cache: dict = {}
        self.fixed_demand: DemandResult | None = None   # set to hold demand constant

    @classmethod
    def for_city(cls, city: City, gap_tol: float | None = None) -> "Evaluator":
        """An evaluator using the calibrated demand settings stored with the city, if any."""
        p = city.meta.get("calibration") or {}
        from ..validate.calibrate import demand_kw as _kw
        demand_kw = _kw(p) if p else {}
        sim_kw = {"gap_tol": gap_tol} if gap_tol else {}
        return cls(demand_kw=demand_kw, sim_kw=sim_kw)

    def run(self, city: City, progress=None, od_scale: float | None = None) -> ModelRun:
        key = (id(city), city.version, od_scale)
        if key in self._cache:
            return self._cache[key]
        cn = city.network.compile()
        zone_ids = sorted(z for z, zone in city.zones.items() if zone.centroid_node is not None)
        origins = np.array([cn.node_index[city.zones[z].centroid_node] for z in zone_ids])
        dests = np.array([cn.sink_index[city.zones[z].centroid_node] for z in zone_ids])

        ff = self._skim(cn, np.where(cn.drive_ok, cn.fft, np.inf), origins, dests, cn.drive_ok)
        if self.fixed_demand is not None:
            dem = self.fixed_demand
        else:
            dem = self.demand.run(city, ff, zone_ids)
        od = dem.od * self.demand_scale * (od_scale if od_scale is not None else 1.0)
        res = self.sim.run(cn, origins, dests, od, progress=progress)
        car = self._skim(cn, res.time, origins, dests, cn.drive_ok)
        walk = self._skim(cn, cn.length / WALK_SPEED_MS, origins, dests, cn.walk_ok)
        run = ModelRun(cn, zone_ids, origins, dests, ff, dem, res, car, walk)
        if len(self._cache) > 8:
            self._cache.clear()
        self._cache[key] = run
        return run

    @staticmethod
    def _skim(cn, arc_seconds, origins, dests, mask) -> np.ndarray:
        w = np.where(np.isfinite(arc_seconds), arc_seconds, 1e9)
        csr, _ = cn.graph(w, mask)
        procs = parallel.get_procs()
        if procs > 1 and len(origins) >= 2 * procs:
            parts = parallel.split(len(origins), procs)
            m = np.vstack(parallel.map_chunks(_skim_chunk, [(csr, origins[sl], dests) for sl in parts]))
        else:
            m = _skim_chunk(csr, origins, dests)
        m[m > 1e6] = np.inf
        return m


def _skim_chunk(csr, origins, dests) -> np.ndarray:
    """Travel minutes from `origins` to `dests` over the graph `csr`."""
    return dijkstra(csr, directed=True, indices=origins)[:, dests] / 60.0
