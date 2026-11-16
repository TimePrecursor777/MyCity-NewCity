"""Census commuter flows: where people really travel to work and study.

Stats NZ publishes, from the 2023 Census, how many people living in each
statistical area 2 (SA2, a suburb) work or study in each other SA2, and how
they get there (CC BY 4.0). This module turns those tables into morning-peak
car trips between model zones:

* Work: people who drive a private or company vehicle to work.
* Education: students who drive themselves, plus the cars that drop children
  and students off (passengers / `occupancy`). Half of those drop-off cars head
  home again in the same hour (`school_return`); the rest carry on to work and
  are already counted as commuters. A home district counts the cars leaving
  it; a district with a school counts arrivals there.
* Only a share of daily commuters travel in the peak hour (`work_peak`,
  `school_peak`); both are calibrated.

Flows are kept at "district" level: each SA2 in the model, plus one district
per gateway for people living or working outside the modelled area. They are
spread over the zones inside a district at run time: origins by population,
work destinations by jobs, study destinations by population and jobs.

Suppressed cells (fewer than 6 people, shown as -999) are estimated from the
row total and the mode shares across all rows.
"""
from __future__ import annotations

import csv
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

SUPPRESSED_TOTAL = 3.0   # a suppressed row total is 1-5 people
MAX_KM = 120.0           # further away: not a daily commute (e.g. a head office in Auckland)

WORK_CAR = ("2023_Drive_a_private_car_truck_or_van", "2023_Drive_a_company_car_truck_or_van")
EDU_DRIVE = ("2023_Drive_a_car_truck_or_van",)
EDU_PASSENGER = ("2023_Passenger_in_a_car_truck_or_van",)
AT_HOME = ("2023_Work_at_home", "2023_Study_at_home")


def read_flows(path: Path) -> list[dict]:
    """Rows of (home SA2, destination SA2, people by mode) with suppressed cells estimated."""
    with open(path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    head, body = rows[0], rows[1:]
    modes = [k for k, h in enumerate(head) if h.startswith("2023_") and h != "2023_Total_stated"]
    total_col = head.index("2023_Total_stated")
    # mode shares over all rows, from cells that are not suppressed
    share = np.zeros(len(modes))
    for r in body:
        v = np.array([float(r[k]) for k in modes])
        share += np.where(v > 0, v, 0)
    share /= max(share.sum(), 1.0)
    out = []
    for r in body:
        v = np.array([float(r[k]) for k in modes])
        total = float(r[total_col])
        if total < 0:
            total = SUPPRESSED_TOTAL
        sup = v < 0
        v[sup] = 0.0
        rest = max(total - v.sum(), 0.0)
        if sup.any() and rest > 0:
            w = share * sup
            v += rest * w / max(w.sum(), 1e-12)
        out.append({"o": r[0], "d": r[3], **{head[k]: float(x) for k, x in zip(modes, v)}})
    return out


def car_trips(row: dict, kind: str, occupancy: float = 1.5, school_return: float = 0.5) -> tuple[float, float]:
    """(cars home -> destination, cars destination -> home) per day for one flow row."""
    if kind == "work":
        return sum(row.get(c, 0.0) for c in WORK_CAR), 0.0
    drop = sum(row.get(c, 0.0) for c in EDU_PASSENGER) / occupancy
    return sum(row.get(c, 0.0) for c in EDU_DRIVE) + drop, drop * school_return


def build_census(city, work_csv: Path, edu_csv: Path, points_csv: Path, sa2_of_zone: dict[int, str],
                 occupancy: float = 1.5, school_return: float = 0.5) -> dict:
    """District-level daily car trips for city.meta["census"].

    sa2_of_zone: internal zone id -> SA2 code. Gateways (external zones) become
    districts for everywhere outside; an outside SA2 is joined to the gateways
    on the cheapest straight-line route to the destination (within 25%),
    shared by their counted traffic.
    """
    pts = {}
    with open(points_csv, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            pts[r["sa2_code"]] = (float(r["x"]), float(r["y"]))
    inside = sorted(set(sa2_of_zone.values()))
    gates = [z for z in city.zones.values() if z.kind == "external"]
    districts = [f"sa2:{c}" for c in inside] + [f"gate:{z.id}" for z in gates]
    di = {d: k for k, d in enumerate(districts)}
    n = len(districts)

    def gate_split(outside: str, inner: str) -> list[tuple[int, float]]:
        if outside not in pts or inner not in pts:
            return []
        p, q = pts[outside], pts[inner]
        if math.dist(p, q) > MAX_KM * 1000:
            return []
        cost = [(math.dist(p, (g.x, g.y)) + math.dist((g.x, g.y), q), g) for g in gates]
        best = min(c for c, _ in cost)
        near = [(g, g.ext_in + g.ext_out) for c, g in cost if c <= 1.25 * best]
        tot = sum(w for _, w in near) or 1.0
        return [(di[f"gate:{g.id}"], w / tot) for g, w in near]

    out = {}
    notes = {}
    inside_set = set(inside)
    for kind, path in (("work", work_csv), ("edu", edu_csv)):
        m = np.zeros((n, n)); back_m = np.zeros((n, n))     # [home district, destination district]
        lost = 0.0
        for row in read_flows(path):
            o, d = row["o"], row["d"]
            if o not in inside_set and d not in inside_set:
                continue
            go, back = car_trips(row, kind, occupancy, school_return)
            if go + back <= 0:
                continue
            if o in inside_set and d in inside_set:
                a, b = [(di[f"sa2:{o}"], 1.0)], [(di[f"sa2:{d}"], 1.0)]
            elif o in inside_set:
                a, b = [(di[f"sa2:{o}"], 1.0)], gate_split(d, o)
            else:
                a, b = gate_split(o, d), [(di[f"sa2:{d}"], 1.0)]
            if not a or not b:
                lost += go + back
                continue
            for i, wa in a:
                for j, wb in b:
                    m[i, j] += go * wa * wb
                    back_m[i, j] += back * wa * wb
        out[kind] = m.round(2).tolist()
        out[kind + "_back"] = back_m.round(2).tolist()
        notes[kind] = {"daily_car_trips": round(float(m.sum() + back_m.sum())), "not_placed": round(lost)}
    return {"districts": districts, "work": out["work"], "edu": out["edu"], "edu_back": out["edu_back"], "notes": notes,
            "occupancy": occupancy, "school_return": school_return,
            "source": "Stats NZ 2023 Census main means of travel to work / education by SA2 (CC BY 4.0)"}


def zone_weights(city, census: dict, zone_ids: list[int], sa2_of_zone: dict[int, str] | None = None):
    """Matrices (zones x districts) spreading district trips over zones:
    origins by population, work by jobs, education by population + jobs."""
    if sa2_of_zone is None:
        sa2_of_zone = census_sa2_of_zone(city)
    di = {d: k for k, d in enumerate(census["districts"])}
    nz, nd = len(zone_ids), len(di)
    raw = {k: np.zeros((nz, nd)) for k in ("home", "work", "edu")}
    for r, zid in enumerate(zone_ids):
        z = city.zones[zid]
        if z.kind == "external":
            k = di.get(f"gate:{zid}")
            if k is not None:
                for m in raw.values():
                    m[r, k] = 1.0
            continue
        k = di.get(f"sa2:{sa2_of_zone.get(zid, '')}")
        if k is None:
            continue
        raw["home"][r, k] = z.population
        raw["work"][r, k] = z.jobs
        raw["edu"][r, k] = z.population + z.jobs
    out = {}
    for name, m in raw.items():
        col = m.sum(axis=0, keepdims=True)
        out[name] = np.divide(m, col, out=np.zeros_like(m), where=col > 0)
    return out


def census_sa2_of_zone(city) -> dict[int, str]:
    return {int(k): v for k, v in city.meta.get("census_sa2", {}).items()}


def census_od(city, zone_ids: list[int], work_peak: float, school_peak: float, _cache={}) -> np.ndarray | None:
    """Peak-hour car trips between zones from the census, or None if the city has no census data."""
    c = city.meta.get("census")
    if not c:
        return None
    key = (id(c), tuple(zone_ids))
    if key not in _cache:
        w = zone_weights(city, c, zone_ids)
        H = w["home"]
        _cache.clear()
        edu = H @ np.array(c["edu"]) @ w["edu"].T
        if "edu_back" in c:                           # drop-off cars heading home: destination -> home
            edu = edu + (H @ np.array(c["edu_back"]) @ w["edu"].T).T
        _cache[key] = (H @ np.array(c["work"]) @ w["work"].T, edu)
    work, edu = _cache[key]
    return work_peak * work + school_peak * edu
