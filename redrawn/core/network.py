"""Road network model.

Coordinates are metres in a projected CRS (NZTM2000, EPSG:2193, for New Zealand data).
A `Road` is a physical segment between two nodes. It may be one-way or two-way;
`lanes` is lanes *per direction*. For routing, roads are expanded into directed
arcs by `Network.compile()`, which returns a `CompiledNetwork` of numpy arrays.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, asdict

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

# Per-lane capacity (passenger-car units per hour) and default speeds by road class.
# Values follow typical NZ/Austroads planning figures; override in config.
ROAD_CLASSES: dict[str, dict] = {
    "motorway":  {"cap_per_lane": 2000, "speed_kph": 100, "lanes": 2},
    "trunk":     {"cap_per_lane": 1600, "speed_kph": 80,  "lanes": 2},
    "arterial":  {"cap_per_lane": 1000, "speed_kph": 50,  "lanes": 2},
    "collector": {"cap_per_lane": 800,  "speed_kph": 50,  "lanes": 1},
    "local":     {"cap_per_lane": 600,  "speed_kph": 40,  "lanes": 1},
    "path":      {"cap_per_lane": 0,    "speed_kph": 0,   "lanes": 0},  # walk/cycle only
    "connector": {"cap_per_lane": 99999, "speed_kph": 30, "lanes": 1},  # zone centroid link
}

CLASS_RANK = {"motorway": 5, "trunk": 4, "arterial": 3, "collector": 2, "local": 1}

WALK_SPEED_MS = 1.33  # 4.8 km/h


@dataclass
class Node:
    id: int
    x: float
    y: float
    kind: str = "junction"  # junction | centroid
    control: str = ""       # "" | signal | roundabout | stop ...
    delay_s: float = 0.0    # average delay for traffic entering this junction (signals etc.)
    group: int = -1         # junctions of one roundabout or intersection: delay charged once, on entry
    give_way_s: float = 0.0  # uncontrolled junction: delay for approaches below the highest road class
                             # there (equal-class approaches pay half), set by calibration


@dataclass
class Road:
    id: int
    u: int
    v: int
    length_m: float
    kind: str = "local"
    lanes: int = 1
    speed_kph: float = 50.0
    oneway: bool = False
    name: str = ""
    ref: str = ""                 # other name, e.g. "State Highway 23" for Massey Street
    drive: bool = True
    walk: bool = True
    protected: bool = False      # optimisers may not change it
    cap_per_lane: float | None = None
    capacity_factor: float = 1.0  # temporary reductions, e.g. roadworks
    ff_speed_factor: float = 1.0  # real free-flow speed / posted limit (intersections, parking); calibrated
    geom: list | None = None      # optional polyline [[x, y], ...] from u to v, for drawing
    source: str = ""              # e.g. "osm:way/12345"

    @property
    def capacity_vph(self) -> float:
        cpl = self.cap_per_lane if self.cap_per_lane is not None else ROAD_CLASSES.get(self.kind, ROAD_CLASSES["local"])["cap_per_lane"]
        return max(cpl * self.lanes * self.capacity_factor, 1.0)

    @property
    def free_flow_s(self) -> float:
        return self.length_m / max(self.speed_kph * self.ff_speed_factor / 3.6, 0.1)


@dataclass
class CompiledNetwork:
    """Directed arc arrays for fast routing. Indices are positions, not ids."""
    node_ids: np.ndarray
    node_index: dict[int, int]
    xy: np.ndarray            # (n, 2)
    tail: np.ndarray          # arc -> node index
    head: np.ndarray
    length: np.ndarray        # m
    fft: np.ndarray           # free-flow time, s
    cap: np.ndarray           # veh/h
    road_id: np.ndarray       # arc -> Road.id
    walk_ok: np.ndarray       # bool per arc
    drive_ok: np.ndarray
    sink_index: dict = field(default_factory=dict)  # centroid id -> arrival node index

    @property
    def n_nodes(self) -> int:
        return len(self.node_ids)

    def graph(self, weights: np.ndarray, mask: np.ndarray | None = None):
        """CSR graph for given arc weights. Parallel arcs keep the cheapest.

        Returns (csr, best_arc) where best_arc[(i,j)] gives the arc index used.
        """
        w = np.maximum(weights.astype(float), 1e-6)
        idx = np.arange(len(w)) if mask is None else np.flatnonzero(mask)
        t, h, ww = self.tail[idx], self.head[idx], w[idx]
        order = np.lexsort((ww, h, t))          # by tail, head, then weight
        t, h, ww, idx = t[order], h[order], ww[order], idx[order]
        keep = np.ones(len(t), bool)
        keep[1:] = (t[1:] != t[:-1]) | (h[1:] != h[:-1])
        t, h, ww, idx = t[keep], h[keep], ww[keep], idx[keep]
        n = self.n_nodes
        csr = csr_matrix((ww, (t, h)), shape=(n, n))
        csr.sort_indices()
        # Rows/cols are unique and already in (row, col) order, so csr.data[k]
        # corresponds to idx[k].
        assert csr.nnz == len(idx)
        return csr, idx

    def shortest(self, weights: np.ndarray, sources, mask: np.ndarray | None = None, limit=np.inf):
        """Distances and predecessor arcs from each source node index."""
        csr, arc_of = self.graph(weights, mask)
        dist, pred = dijkstra(csr, directed=True, indices=sources, return_predecessors=True, limit=limit)
        return dist, pred, csr, arc_of


@dataclass
class Network:
    nodes: dict[int, Node] = field(default_factory=dict)
    roads: dict[int, Road] = field(default_factory=dict)
    version: int = 0   # bumps on every edit; used for cache invalidation

    # ---- editing -------------------------------------------------------
    def _touch(self):
        self.version += 1

    def add_node(self, x: float, y: float, kind="junction", id: int | None = None) -> Node:
        nid = id if id is not None else (max(self.nodes, default=-1) + 1)
        n = Node(nid, float(x), float(y), kind)
        self.nodes[nid] = n
        self._touch()
        return n

    def add_road(self, u: int, v: int, id: int | None = None, length_m: float | None = None, **kw) -> Road:
        rid = id if id is not None else (max(self.roads, default=-1) + 1)
        if length_m is None:
            a, b = self.nodes[u], self.nodes[v]
            length_m = math.hypot(a.x - b.x, a.y - b.y)
        kind = kw.get("kind", "local")
        defaults = ROAD_CLASSES.get(kind, ROAD_CLASSES["local"])
        kw.setdefault("lanes", defaults["lanes"])
        kw.setdefault("speed_kph", defaults["speed_kph"])
        if kind == "path":
            kw.setdefault("drive", False)
        r = Road(rid, u, v, max(float(length_m), 1.0), **kw)
        self.roads[rid] = r
        self._touch()
        return r

    def remove_road(self, rid: int) -> Road:
        r = self.roads.pop(rid)
        self._touch()
        return r

    def restore_road(self, road: Road):
        self.roads[road.id] = road
        self._touch()

    def update_road(self, rid: int, **changes) -> dict:
        """Set attributes; returns previous values so the edit can be undone."""
        r = self.roads[rid]
        old = {k: getattr(r, k) for k in changes}
        for k, v in changes.items():
            setattr(r, k, v)
        self._touch()
        return old

    # ---- queries ---------------------------------------------------------
    def bounds(self):
        xs = [n.x for n in self.nodes.values()]
        ys = [n.y for n in self.nodes.values()]
        return min(xs), min(ys), max(xs), max(ys)

    def nearest_node(self, x: float, y: float, kind="junction") -> int:
        best, bd = None, math.inf
        for n in self.nodes.values():
            if n.kind != kind:
                continue
            d = (n.x - x) ** 2 + (n.y - y) ** 2
            if d < bd:
                best, bd = n.id, d
        return best

    def compile(self) -> CompiledNetwork:
        ids = np.array(sorted(self.nodes), dtype=np.int64)
        index = {int(i): k for k, i in enumerate(ids)}
        xy = [[self.nodes[i].x, self.nodes[i].y] for i in ids]
        # Each centroid gets a separate sink index: trips leave from the centroid
        # and arrive at its sink, so no route can pass *through* a zone centroid.
        sink = {}
        for i in ids:
            if self.nodes[int(i)].kind == "centroid":
                sink[int(i)] = len(xy)
                xy.append([self.nodes[int(i)].x, self.nodes[int(i)].y])
        xy = np.array(xy, float).reshape(-1, 2)
        node_ids = np.concatenate([ids, np.array([-1 - k for k in range(len(sink))], np.int64)])
        T, H, L, F, C, R, W, D = [], [], [], [], [], [], [], []
        top: dict[int, int] = {}     # junction -> highest road class meeting there (give-way junctions only)
        for r in self.roads.values():
            rk = CLASS_RANK.get(r.kind, 0)
            if r.drive and r.lanes > 0 and rk:
                for e in (r.u, r.v):
                    if self.nodes[e].give_way_s > 0:
                        top[e] = max(top.get(e, 0), rk)
        for _, r in sorted(self.roads.items()):   # id order: reproducible results
            dirs = [(r.u, r.v)] if r.oneway else [(r.u, r.v), (r.v, r.u)]
            for a, b in dirs:
                T.append(index[a]); H.append(sink.get(b, index[b])); L.append(r.length_m)
                drive = r.drive and r.lanes > 0 and r.speed_kph > 0
                na, nb = self.nodes[a], self.nodes[b]
                same = nb.group >= 0 and na.group == nb.group     # moving within one junction
                gw = 0.0
                if nb.give_way_s > 0 and not same and nb.control == "" and b in top:
                    rk = CLASS_RANK.get(r.kind, 0)
                    gw = nb.give_way_s * (1.0 if rk < top[b] else 0.5)
                F.append(r.free_flow_s + (0.0 if same else nb.delay_s) + gw if drive else np.inf)
                C.append(r.capacity_vph if drive else 1.0)
                R.append(r.id); W.append(r.walk); D.append(drive)
        return CompiledNetwork(node_ids, index, xy, np.array(T, np.int64), np.array(H, np.int64),
                               np.array(L, float), np.array(F, float), np.array(C, float),
                               np.array(R, np.int64), np.array(W, bool), np.array(D, bool), sink)

    # ---- serialisation ---------------------------------------------------
    def to_dict(self) -> dict:
        return {"nodes": [asdict(n) for n in self.nodes.values()],
                "roads": [asdict(self.roads[k]) for k in sorted(self.roads)]}

    @classmethod
    def from_dict(cls, d: dict) -> "Network":
        net = cls()
        for n in d["nodes"]:
            net.nodes[n["id"]] = Node(**n)
        for r in d["roads"]:
            net.roads[r["id"]] = Road(**r)
        return net
