"""Travel demand: how many car trips go from each zone to each other zone.

Method: classic four-step model, first two steps.
 1. Trip generation: productions = residents x trip rate, attractions = jobs (+ a
    share of residents, for shops, schools and visits).
 2. Distribution: doubly-constrained gravity model. Trips between i and j are
    proportional to P_i * A_j * exp(-beta * cost_ij), balanced so every zone's
    row and column totals match (Furness / iterative proportional fitting).

Rates are for the morning peak hour. `HOURLY_PROFILE` scales them across the day.
Calibrate `trip_rate`, `beta` and `car_share` against Waikato traffic counts and
census journey-to-work data before trusting absolute numbers.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..core.city import City
from ..core.registry import register

# Share of daily car trips in each hour (00..23). Typical NZ urban profile; sums to 1.
_raw = np.array([0.4, 0.2, 0.1, 0.1, 0.3, 1.2, 3.8, 7.6, 8.6, 5.8, 5.0, 5.4,
                 5.8, 5.8, 6.0, 7.4, 8.2, 8.4, 6.2, 4.2, 3.2, 2.4, 1.6, 0.8])
HOURLY_PROFILE = _raw / _raw.sum()


@dataclass
class DemandResult:
    zone_ids: list[int]
    od: np.ndarray            # vehicles per hour, peak hour
    beta: float
    notes: str


@register("demand", "gravity")
class GravityDemand:
    """Doubly-constrained gravity model on free-flow car times."""

    def __init__(self, trip_rate: float = 0.35, car_share: float = 0.82, beta: float = 0.08,
                 other_attraction: float = 0.25, iterations: int = 100, tol: float = 1e-6,
                 through_share: float = 0.0, through_min_km: float = 8.0, reverse_share: float = 0.0,
                 work_peak: float | None = None, school_peak: float | None = None):
        self.trip_rate = trip_rate               # peak-hour person trips per resident
        self.car_share = car_share               # share of those trips by car (driver)
        self.beta = beta                         # per minute
        self.other_attraction = other_attraction
        self.iterations, self.tol = iterations, tol
        # Through traffic: this share of the traffic entering at a state highway gateway
        # (zone.code == "SH") is passing through to another gateway at least
        # `through_min_km` away, e.g. Auckland to Tauranga on the Waikato Expressway.
        self.through_share, self.through_min_km = through_share, through_min_km
        # Not every peak trip runs home -> work: school drop-off returns, night-shift
        # workers heading home and business trips go the other way. This share of
        # the city's trips is turned round (total unchanged).
        self.reverse_share = reverse_share
        # Census commuting (see demand/census.py): if the city carries census flows,
        # this share of daily car commuters / school trips travel in the peak hour.
        # The gravity model then covers the other trips (shopping, business, visits)
        # and `trip_rate` means other trips per resident.
        self.work_peak, self.school_peak = work_peak, school_peak

    def run(self, city: City, cost_min: np.ndarray, zone_ids: list[int]) -> DemandResult:
        zones = [city.zones[z] for z in zone_ids]
        ext = np.array([getattr(z, "kind", "internal") == "external" for z in zones])
        # internal zones: trips from residents; external gateways: counted traffic in and out
        P = np.where(ext, [getattr(z, "ext_in", 0.0) for z in zones],
                     np.array([z.population for z in zones]) * self.trip_rate * self.car_share)
        A_int = np.array([z.jobs + self.other_attraction * z.population for z in zones], float)
        A_int[ext] = 0.0
        A_ext = np.where(ext, [getattr(z, "ext_out", 0.0) for z in zones], 0.0)
        thru = self._through(zones, ext, P, A_ext)
        P = np.maximum(P - thru.sum(axis=1), 0.0)
        A_ext = np.maximum(A_ext - thru.sum(axis=0), 0.0)
        base = None
        if self.work_peak is not None:
            from .census import census_od
            base = census_od(city, zone_ids, self.work_peak, self.school_peak or 0.0)
        if base is not None:
            # counted gateway traffic not explained by commuting is left to the gravity model
            P = np.where(ext, np.maximum(P - base.sum(axis=1), 0.0), P)
            A_ext = np.where(ext, np.maximum(A_ext - base.sum(axis=0), 0.0), 0.0)
        # attractions must total the same as productions: scale the internal part
        room = max(P.sum() - A_ext.sum(), 0.0)
        A = A_ext + (A_int * room / A_int.sum() if A_int.sum() > 0 else 0.0)
        c = np.where(np.isfinite(cost_min), cost_min, 1e6)
        F = np.exp(-self.beta * c)
        np.fill_diagonal(F, 0.0)                  # intrazonal trips do not use the network
        if thru.any():
            F[np.ix_(ext, ext)] = 0.0             # gateway-to-gateway trips are the through matrix
        a = np.ones(len(P)); b = np.ones(len(P))
        # T_ij = a_i P_i b_j A_j F_ij with a_i = 1 / sum_j b_j A_j F_ij, b_j = 1 / sum_i a_i P_i F_ij
        for _ in range(self.iterations):
            ra = F @ (b * A)
            a = np.divide(1.0, ra, out=np.zeros_like(P), where=ra > 0)
            rb = F.T @ (a * P)
            b_new = np.divide(1.0, rb, out=np.zeros_like(A), where=rb > 0)
            if np.max(np.abs(b_new - b)) < self.tol * max(b.max(), 1):
                b = b_new
                break
            b = b_new
        od = (a * P)[:, None] * (b * A)[None, :] * F
        if self.reverse_share > 0:
            od = (1 - self.reverse_share) * od + self.reverse_share * od.T
        od = od + thru
        if base is not None:
            od = od + base
        note = f"{od.sum():,.0f} car trips in the peak hour between {len(P)} zones"
        if base is not None:
            note += f", {base.sum():,.0f} of them census commuting"
        if thru.any():
            note += f", of which {thru.sum():,.0f} pass through"
        return DemandResult(zone_ids, od, self.beta, note)

    def _through(self, zones, ext, P, A_ext) -> np.ndarray:
        n = len(zones)
        T = np.zeros((n, n))
        if self.through_share <= 0:
            return T
        sh = np.array([e and getattr(z, "code", "") == "SH" for z, e in zip(zones, ext)])
        idx = np.flatnonzero(sh)
        if len(idx) < 2:
            return T
        xy = np.array([[zones[k].x, zones[k].y] for k in idx])
        far = np.hypot(*(xy[:, None, :] - xy[None, :, :]).transpose(2, 0, 1)) >= self.through_min_km * 1000
        w = far * A_ext[idx][None, :]
        rows = w.sum(axis=1, keepdims=True)
        share = np.divide(w, rows, out=np.zeros_like(w), where=rows > 0)
        T[np.ix_(idx, idx)] = self.through_share * P[idx][:, None] * share
        return T
