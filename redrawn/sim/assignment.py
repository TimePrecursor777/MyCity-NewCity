"""Traffic assignment: which roads people drive on, and how congested they get.

Method: static user equilibrium (Wardrop's first principle). No driver can save
time by switching route. Solved with the Frank-Wolfe algorithm and the BPR
volume-delay function:

    t(x) = t0 * (1 + alpha * (x / capacity) ** beta),  alpha=0.15, beta=4

Convergence is measured by the relative gap. Planning models typically use
1e-4 or tighter; we default to 1e-4 for accuracy.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from scipy.sparse.csgraph import dijkstra

from ..core import parallel
from ..core.network import CompiledNetwork
from ..core.registry import register


@dataclass
class AssignmentResult:
    flow: np.ndarray           # veh/h per arc
    time: np.ndarray           # congested travel time per arc, s
    vc: np.ndarray             # volume / capacity
    gap: float
    iterations: int
    vehicle_hours: float
    vehicle_km: float
    history: list = field(default_factory=list)


def bpr(fft, flow, cap, alpha=0.15, beta=4.0):
    return fft * (1.0 + alpha * (flow / cap) ** beta)


def _bpr_integral(fft, flow, cap, alpha=0.15, beta=4.0):
    return fft * (flow + alpha * cap / (beta + 1) * (flow / cap) ** (beta + 1))


def all_or_nothing(cn: CompiledNetwork, cost: np.ndarray, origins: np.ndarray, od: np.ndarray,
                   dests: np.ndarray) -> np.ndarray:
    """Load every OD pair onto its current shortest path. Returns arc flows.

    Origins are independent, so with several cores (see core.parallel) they are split into
    chunks that are searched and loaded in separate processes; the chunk flows are then added.
    """
    csr, arc_of = cn.graph(cost, cn.drive_ok)
    n, n_arcs = cn.n_nodes, len(cost)
    procs = parallel.get_procs()
    if procs > 1 and len(origins) >= 2 * procs:
        parts = parallel.split(len(origins), procs)
        flows = parallel.map_chunks(_aon_chunk, [(csr, arc_of, origins[s], od[s], dests, n, n_arcs) for s in parts])
        return np.sum(flows, axis=0)
    return _aon_chunk(csr, arc_of, origins, od, dests, n, n_arcs)


def _aon_chunk(csr, arc_of, origins, od, dests, n, n_arcs) -> np.ndarray:
    """Shortest paths from `origins` and the arc flows from loading their rows of `od`."""
    dist, pred = dijkstra(csr, directed=True, indices=origins, return_predecessors=True)
    # csr entries are sorted by (tail, head), so tail*n+head is a sorted key array
    rows = np.repeat(np.arange(n), np.diff(csr.indptr))
    keys = rows.astype(np.int64) * n + csr.indices
    if _load_tree_jit is not None:
        return _load_tree_jit(dist, pred.astype(np.int64), np.asarray(dests, np.int64),
                              np.ascontiguousarray(od, dtype=np.float64), keys, arc_of.astype(np.int64), n, n_arcs)
    flow = np.zeros(n_arcs)
    for k in range(len(origins)):
        p = pred[k]
        tree = np.flatnonzero(p >= 0)               # nodes with a parent in this origin's tree
        if len(tree) == 0:
            continue
        # depth of each node in the tree, found level by level (vectorised)
        depth = np.full(n, -1, np.int64)
        depth[origins[k]] = 0
        todo = tree
        while len(todo):
            par = depth[p[todo]]
            ok = par >= 0
            depth[todo[ok]] = par[ok] + 1
            todo = todo[~ok]
            if ok.sum() == 0:
                break
        load = np.zeros(n)
        np.add.at(load, dests, od[k])
        arc_for = arc_of[np.searchsorted(keys, p[tree].astype(np.int64) * n + tree)]
        arc_of_node = np.full(n, -1, np.int64)
        arc_of_node[tree] = arc_for
        # push loads from the deepest level up to the origin
        order = tree[np.argsort(-depth[tree], kind="stable")]
        dsorted = depth[order]
        cuts = np.flatnonzero(np.diff(dsorted)) + 1
        for level in np.split(order, cuts):
            np.add.at(load, p[level], load[level])
        flow_nodes = tree[load[tree] > 0]
        np.add.at(flow, arc_of_node[flow_nodes], load[flow_nodes])
    return flow


def _load_tree_py(dist, pred, dests, od, keys, arc_of, n, n_arcs):
    """Same result as the numpy path above; compiled with numba when available."""
    flow = np.zeros(n_arcs)
    for k in range(dist.shape[0]):
        load = np.zeros(n)
        for m in range(len(dests)):
            load[dests[m]] += od[k, m]
        order = np.argsort(-dist[k])
        for q in range(n):
            j = order[q]
            L = load[j]
            if L <= 0.0 or not np.isfinite(dist[k, j]):
                continue
            i = pred[k, j]
            if i < 0:
                continue
            pos = np.searchsorted(keys, i * n + j)
            flow[arc_of[pos]] += L
            load[i] += L
    return flow


try:
    import numba
    _load_tree_jit = numba.njit(cache=True)(_load_tree_py)
except Exception:  # numba missing or unsupported Python: fall back to numpy path
    _load_tree_jit = None


@register("simulator", "static_equilibrium")
class StaticEquilibrium:
    def __init__(self, max_iter: int = 1000, gap_tol: float = 1e-4, alpha: float = 0.15, beta: float = 4.0,
                 method: str = "cfw"):
        """method: "cfw" (conjugate Frank-Wolfe, default, much faster) or "fw" (classic)."""
        self.max_iter, self.gap_tol, self.alpha, self.beta = max_iter, gap_tol, alpha, beta
        self.method = method
        self.cfw_delta = 0.2   # tested: 0.2 converges fastest on both test and Hamilton networks

    def run(self, cn: CompiledNetwork, origins: np.ndarray, dests: np.ndarray, od: np.ndarray,
            progress=None) -> AssignmentResult:
        fft = np.where(cn.drive_ok, cn.fft, 1e9)
        cap = cn.cap
        x = all_or_nothing(cn, fft, origins, od, dests)
        gap, history, it = np.inf, [], 0
        s_prev = None
        for it in range(1, self.max_iter + 1):
            t = bpr(fft, x, cap, self.alpha, self.beta)
            y = all_or_nothing(cn, t, origins, od, dests)
            tstt = float(np.dot(x, t))
            sptt = float(np.dot(y, t))
            gap = (tstt - sptt) / tstt if tstt > 0 else 0.0
            history.append(gap)
            if progress:
                progress(it, gap)
            if gap < self.gap_tol:
                break
            s = y
            if self.method == "cfw" and s_prev is not None:
                # Conjugate Frank-Wolfe (Mitradjieva & Lindberg 2013): mix the new
                # all-or-nothing solution with the previous search target so the
                # direction is conjugate w.r.t. the (diagonal) Hessian of the objective.
                H = fft * self.alpha * self.beta * np.power(np.maximum(x, 0) / cap, self.beta - 1) / cap
                a_ = s_prev - x
                N = float(np.dot(a_ * H, y - x))
                D = float(np.dot(a_ * H, y - s_prev))
                lam = N / D if D != 0 else 0.0
                lam = min(max(lam, 0.0), 1 - self.cfw_delta)
                s = lam * s_prev + (1 - lam) * y
            d = s - x
            # bisection on the derivative of the Beckmann objective
            lo, hi = 0.0, 1.0
            for _ in range(30):
                mid = (lo + hi) / 2
                g = np.dot(d, bpr(fft, x + mid * d, cap, self.alpha, self.beta))
                lo, hi = (mid, hi) if g < 0 else (lo, mid)
            step = (lo + hi) / 2
            x = x + step * d
            # restart from plain Frank-Wolfe if the conjugate direction has stopped making progress
            s_prev = s if step > 1e-6 else None
        t = bpr(fft, x, cap, self.alpha, self.beta)
        drive = cn.drive_ok
        return AssignmentResult(flow=x, time=np.where(drive, t, np.inf), vc=np.where(drive, x / cap, 0.0),
                                gap=gap, iterations=it,
                                vehicle_hours=float(np.dot(x[drive], t[drive]) / 3600),
                                vehicle_km=float(np.dot(x[drive], cn.length[drive]) / 1000),
                                history=history)
