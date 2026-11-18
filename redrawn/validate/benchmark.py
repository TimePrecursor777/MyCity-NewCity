"""Benchmark the model against real-world observations.

Two independent checks:

1. Traffic counts. Each count site is matched to the modelled road it sits on
   (nearest road within 40 m with the same name). Daily counts (ADT) are
   converted to the morning peak hour with the model's own hourly profile
   (8-9am = 8.7% of daily traffic), then compared using the GEH statistic:

       GEH = sqrt( 2 (M - C)^2 / (M + C) )      M = modelled, C = counted, veh/h

   Common acceptance targets (UK DMRB TAG M3.1, used widely in NZ practice):
   GEH < 5 at 85% or more of sites; modelled vs counted R^2 above 0.9.

2. Travel times. Each measured route (Hamilton City Council AM peak 2025) is
   matched to the model's quickest route between the same two points. Target:
   85% of routes within +-15% of the measured time.
"""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field, asdict
from pathlib import Path

import numpy as np

from ..core.city import City
from ..data.hamilton import same_road
from ..demand.gravity import HOURLY_PROFILE
from ..sim.model import ModelRun

AM_PEAK_SHARE = float(HOURLY_PROFILE[8])
COMPASS = {"North": (0, 1), "South": (0, -1), "East": (1, 0), "West": (-1, 0)}


def geh(m, c):
    m, c = np.asarray(m, float), np.asarray(c, float)
    return np.sqrt(2 * (m - c) ** 2 / np.maximum(m + c, 1e-9))


@dataclass
class CountMatch:
    site: str
    road: str
    where: str
    direction: str
    adt: float
    year: int
    road_id: int
    match_m: float
    observed_vph: float = 0.0
    modelled_vph: float = 0.0
    geh: float = 0.0
    kind: str = ""
    holdout: bool = False
    twin_id: int = -1     # the other carriageway of a divided road, if the site covers both
    peak_vph: float | None = None   # measured peak-hour flow, where the count has one


@dataclass
class TimeMatch:
    id: int
    name: str
    direction: str
    observed_s: float
    modelled_s: float = 0.0
    freeflow_s: float = 0.0
    obs_length_m: float = 0.0
    model_length_m: float = 0.0
    error_pct: float = 0.0
    samples: int = 0


@dataclass
class BenchmarkReport:
    counts: list[CountMatch] = field(default_factory=list)
    times: list[TimeMatch] = field(default_factory=list)
    unmatched_counts: int = 0
    unmatched_times: int = 0
    summary: dict = field(default_factory=dict)

    def write(self, folder: str | Path):
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        for name, rows in (("counts.csv", self.counts), ("travel_times.csv", self.times)):
            if rows:
                with open(folder / name, "w", newline="", encoding="utf-8") as fh:
                    w = csv.DictWriter(fh, fieldnames=list(asdict(rows[0])))
                    w.writeheader()
                    for r in rows:
                        w.writerow({k: (round(v, 2) if isinstance(v, float) else v) for k, v in asdict(r).items()})
        (folder / "summary.md").write_text(self.markdown(), encoding="utf-8")

    def markdown(self) -> str:
        s = self.summary
        lines = ["# Benchmark against observations", ""]
        for key, title in (("all", "All count sites"), ("calibration", "Calibration sites"),
                           ("holdout", "Hold-out sites (not used for calibration)")):
            c = s.get(key)
            if not c:
                continue
            lines += [f"## {title}", "",
                      "| Measure | Result | Common target |", "|---|---|---|",
                      f"| Sites | {c['n']} | |",
                      f"| GEH < 5 | {c['geh5']:.0%} | ≥ 85% |",
                      f"| GEH < 10 | {c['geh10']:.0%} | ≈ 100% |",
                      f"| R² (modelled vs counted) | {c['r2']:.2f} | > 0.90 |",
                      f"| Total modelled ÷ counted | {c['ratio']:.2f} | 0.95–1.05 |",
                      f"| Median GEH | {c['median_geh']:.1f} | |", ""]
            if c.get("by_kind"):
                lines += ["| Road type | Sites | GEH < 5 | Modelled ÷ counted |", "|---|---|---|---|"]
                for k, v in c["by_kind"].items():
                    lines.append(f"| {k} | {v['n']} | {v['geh5']:.0%} | {v['ratio']:.2f} |")
                lines.append("")
        t = s.get("times")
        if t:
            lines += ["## Morning-peak travel times", "",
                      "| Measure | Result | Common target |", "|---|---|---|",
                      f"| Routes compared | {t['n']} | |",
                      f"| Within ±15% | {t['within15']:.0%} | ≥ 85% |",
                      f"| Median error | {t['median_err']:+.0%} | ≈ 0% |",
                      f"| Median absolute error | {t['median_abs']:.0%} | |", ""]
        lines += [f"Unmatched count sites: {self.unmatched_counts}. Unmatched travel-time routes: {self.unmatched_times}.",
                  "", "Observed peak hour = daily count × " + f"{AM_PEAK_SHARE:.3f} (the model's 8–9am share)."]
        return "\n".join(lines)


# ---------------------------------------------------------------- matching
def _segments(city: City):
    """Every drawable straight piece of every drivable road: arrays for nearest-road search."""
    A, B, R = [], [], []
    net = city.network
    for r in net.roads.values():
        if not r.drive or r.kind == "connector":
            continue
        pts = r.geom or [[net.nodes[r.u].x, net.nodes[r.u].y], [net.nodes[r.v].x, net.nodes[r.v].y]]
        for p, q in zip(pts[:-1], pts[1:]):
            A.append(p); B.append(q); R.append(r.id)
    return np.array(A, float), np.array(B, float), np.array(R)


def _dist_to_segments(pt, A, B):
    d = B - A
    L = (d ** 2).sum(1)
    t = np.clip(((pt - A) * d).sum(1) / np.maximum(L, 1e-9), 0, 1)
    proj = A + t[:, None] * d
    return np.hypot(*(pt - proj).T)


def match_counts(city: City, counts: list[dict], max_m: float = 40.0,
                 twin_m: float = 80.0) -> tuple[list[CountMatch], int]:
    A, B, R = _segments(city)
    roads = city.network.roads
    out, missed = [], 0
    for c in counts:
        pt = np.array([c["x"], c["y"]])
        d = _dist_to_segments(pt, A, B)
        near = np.argsort(d)[:60]
        best = None
        for k in near:
            if d[k] > max_m:
                break
            r = roads[int(R[k])]
            if same_road(c["road"], r):
                best = (d[k], r)
                break
        if best is None:
            missed += 1
            continue
        twin = -1
        if best[1].oneway:
            # divided road: find the other carriageway (same road, opposite direction, close by)
            k0 = int(next(k for k in near if int(R[k]) == best[1].id))
            v0 = B[k0] - A[k0]
            for k in near:
                if d[k] > twin_m:
                    break
                r = roads[int(R[k])]
                if r.id != best[1].id and r.oneway and same_road(c["road"], r) and np.dot(B[k] - A[k], v0) < 0:
                    twin = r.id
                    break
        out.append(CountMatch(c["site"], c["road"], c["where"], c["direction"], c["adt"], c["year"],
                              best[1].id, float(best[0]), kind=best[1].kind, twin_id=twin,
                              peak_vph=c.get("peak_vph")))
    # hold out every second site (by site number) for validation
    for k, m in enumerate(sorted(out, key=lambda m: (m.site, m.direction))):
        m.holdout = (k % 2 == 1)
    return out, missed


def _arc_flow(run: ModelRun, city: City, road_id: int, direction: str, twin_id: int = -1) -> float:
    cn = run.cn
    arcs = np.flatnonzero(np.isin(cn.road_id, [road_id, twin_id] if twin_id >= 0 else [road_id]))
    flows = run.assignment.flow[arcs]
    if direction.startswith("deg:"):
        a = math.radians(float(direction[4:]))
        want = np.array([math.cos(a), math.sin(a)])
    elif direction in COMPASS:
        want = np.array(COMPASS[direction], float)
    else:
        return float(flows.sum())
    if len(arcs) < 2:
        return float(flows.max())
    best, bv = 0, -2.0
    for k, a in enumerate(arcs):
        v = cn.xy[cn.head[a]] - cn.xy[cn.tail[a]]
        cos = float(np.dot(v, want) / max(np.linalg.norm(v), 1e-9))
        if cos > bv:
            best, bv = k, cos
    return float(flows[best])


def match_times(city: City, routes: list[dict], snap_m: float = 60.0):
    from scipy.spatial import cKDTree
    net = city.network
    good = set()
    for r in net.roads.values():
        if r.drive and r.kind != "connector":
            good.add(r.u); good.add(r.v)
    ids = np.array(sorted(good))
    tree = cKDTree(np.array([[net.nodes[i].x, net.nodes[i].y] for i in ids]))
    out, missed = [], 0
    for rt in routes:
        (ds, ks), (de, ke) = tree.query(rt["start"]), tree.query(rt["end"])
        if ds > snap_m or de > snap_m or ks == ke:
            missed += 1
            continue
        out.append((rt, int(ids[ks]), int(ids[ke])))
    return out, missed


# ---------------------------------------------------------------- benchmark
def run_benchmark(city: City, run: ModelRun, counts: list[dict] | None = None, routes: list[dict] | None = None,
                  count_matches=None, time_matches=None) -> BenchmarkReport:
    rep = BenchmarkReport()
    if counts is not None or count_matches is not None:
        if count_matches is None:
            count_matches, rep.unmatched_counts = match_counts(city, counts)
        for m in count_matches:
            m.observed_vph = m.peak_vph if getattr(m, "peak_vph", None) else m.adt * AM_PEAK_SHARE
            m.modelled_vph = _arc_flow(run, city, m.road_id, m.direction, getattr(m, "twin_id", -1))
            m.geh = float(geh(m.modelled_vph, m.observed_vph))
        rep.counts = count_matches
        rep.summary["all"] = summarise_counts(count_matches)
        rep.summary["calibration"] = summarise_counts([m for m in count_matches if not m.holdout])
        rep.summary["holdout"] = summarise_counts([m for m in count_matches if m.holdout])
    if routes is not None or time_matches is not None:
        if time_matches is None:
            time_matches, rep.unmatched_times = match_times(city, routes)
        cn = run.cn
        t_cong = np.where(np.isfinite(run.assignment.time), run.assignment.time, 1e9)
        starts = sorted({s for _, s, _ in time_matches})
        idx = [cn.node_index[s] for s in starts]
        dist, pred, csr, arc_of = cn.shortest(t_cong, idx, mask=cn.drive_ok)
        row = {s: k for k, s in enumerate(starts)}
        for rt, s, e in time_matches:
            k, j = row[s], cn.node_index[e]
            if not np.isfinite(dist[k, j]):
                continue
            # walk the path back to sum length and free-flow time
            L = ff = 0.0
            node, guard = j, 0
            keys = None
            while node != idx[k] and guard < 100000:
                p = pred[k, node]
                if p < 0:
                    break
                a = _arc_between(csr, arc_of, p, node)
                L += cn.length[a]; ff += cn.fft[a]
                node, guard = p, guard + 1
            tm = TimeMatch(rt["id"], rt["name"], rt["direction"], rt["time_s"], float(dist[k, j]), ff,
                           rt["length_m"], L, samples=rt["samples"])
            tm.error_pct = (tm.modelled_s - tm.observed_s) / tm.observed_s
            # skip routes where the model takes a clearly different path
            if rt["length_m"] and abs(L / rt["length_m"] - 1) > 0.25:
                rep.unmatched_times += 1
                continue
            rep.times.append(tm)
        if rep.times:
            e = np.array([t.error_pct for t in rep.times])
            rep.summary["times"] = {"n": len(e), "within15": float((np.abs(e) <= 0.15).mean()),
                                    "median_err": float(np.median(e)), "median_abs": float(np.median(np.abs(e)))}
    return rep


def _arc_between(csr, arc_of, i, j):
    row = slice(csr.indptr[i], csr.indptr[i + 1])
    pos = csr.indptr[i] + np.searchsorted(csr.indices[row], j)
    return arc_of[pos]


def summarise_counts(ms: list[CountMatch]) -> dict:
    if not ms:
        return {}
    M = np.array([m.modelled_vph for m in ms]); C = np.array([m.observed_vph for m in ms])
    G = geh(M, C)
    r2 = float(np.corrcoef(M, C)[0, 1] ** 2) if len(ms) > 2 and M.std() > 0 else 0.0
    by = {}
    for k in sorted({m.kind for m in ms}):
        sub = [m for m in ms if m.kind == k]
        mm = np.array([m.modelled_vph for m in sub]); cc = np.array([m.observed_vph for m in sub])
        by[k] = {"n": len(sub), "geh5": float((geh(mm, cc) < 5).mean()), "ratio": float(mm.sum() / max(cc.sum(), 1e-9))}
    return {"n": len(ms), "geh5": float((G < 5).mean()), "geh10": float((G < 10).mean()), "r2": r2,
            "ratio": float(M.sum() / max(C.sum(), 1e-9)), "median_geh": float(np.median(G)), "by_kind": by}
