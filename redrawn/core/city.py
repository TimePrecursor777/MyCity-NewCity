"""City = road network + land-use zones.

A `Zone` is the unit of land use (in NZ, ideally a Stats NZ SA2 area). Each zone
has a centroid node joined to the road network by connector roads, so trips can
start and end there.
"""
from __future__ import annotations

import gzip
import json
import math
from dataclasses import dataclass, field, asdict
from pathlib import Path

from .network import Network

LAND_USES = ("residential", "mixed", "commercial", "industrial", "green", "rural")


@dataclass
class Zone:
    id: int
    name: str
    x: float
    y: float
    area_m2: float
    population: float = 0.0
    jobs: float = 0.0
    land_use: str = "residential"
    centroid_node: int | None = None
    protected: bool = False
    max_density_pph: float = 250.0   # people per hectare, planning cap
    max_jobs: float | None = None     # job capacity (floor space / zoning); None = unlimited
    source: str = "estimate"          # where the numbers came from
    kind: str = "internal"            # internal | external (a gateway where roads leave the model)
    ext_in: float = 0.0               # external zones: vehicles entering per peak hour
    ext_out: float = 0.0              # external zones: vehicles leaving per peak hour
    code: str = ""                    # official area code, e.g. Stats NZ SA2 2023
    geom: list | None = None          # outline [[x, y], ...] for drawing

    @property
    def density_pph(self) -> float:
        return self.population / max(self.area_m2 / 10_000, 1e-9)


@dataclass
class City:
    name: str
    network: Network = field(default_factory=Network)
    zones: dict[int, Zone] = field(default_factory=dict)
    crs: str = "EPSG:2193"
    meta: dict = field(default_factory=dict)
    zone_version: int = 0

    @property
    def version(self) -> tuple[int, int]:
        return (self.network.version, self.zone_version)

    def touch_zones(self):
        self.zone_version += 1

    def connect_zones(self, max_connectors: int = 4):
        """Create a centroid node for every zone and link it to the nearest junctions."""
        """Zones connect only to junctions on ordinary streets (local, collector,
        arterial), never straight onto a motorway or trunk road."""
        net = self.network
        ok_kinds = {"local", "collector", "arterial"}
        good: set[int] = set()
        for r in net.roads.values():
            if r.drive and r.kind in ok_kinds:
                good.add(r.u); good.add(r.v)
        junctions = [n for n in net.nodes.values() if n.kind == "junction" and n.id in good]
        if not junctions:
            return
        import numpy as np
        xy = np.array([[n.x, n.y] for n in junctions])
        for z in self.zones.values():
            if z.centroid_node is not None and z.centroid_node in net.nodes:
                continue
            c = net.add_node(z.x, z.y, kind="centroid")
            z.centroid_node = c.id
            picks = _spread_inside(xy, z.geom, max_connectors) if z.geom else []
            if not picks:
                d2 = (xy[:, 0] - z.x) ** 2 + (xy[:, 1] - z.y) ** 2
                picks = [int(k) for k in np.argsort(d2)[:max_connectors]]
            for k in picks:
                n = junctions[k]
                d = math.hypot(n.x - z.x, n.y - z.y)
                # connector time ~ driving local streets from the zone's homes to this point
                net.add_road(c.id, n.id, kind="connector", length_m=max(d * 0.5, 50.0), protected=True)

    def totals(self) -> dict:
        return {"population": sum(z.population for z in self.zones.values()),
                "jobs": sum(z.jobs for z in self.zones.values()),
                "zones": len(self.zones), "roads": len(self.network.roads)}

    # ---- persistence ---------------------------------------------------
    def save(self, path: str | Path):
        d = {"format": "redrawn-city/1", "name": self.name, "crs": self.crs, "meta": self.meta,
             "network": self.network.to_dict(), "zones": [asdict(z) for z in self.zones.values()]}
        path = Path(path)
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "wt", encoding="utf-8") as f:
            json.dump(d, f)

    @classmethod
    def load(cls, path: str | Path) -> "City":
        path = Path(path)
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt", encoding="utf-8") as f:
            d = json.load(f)
        city = cls(d["name"], Network.from_dict(d["network"]), crs=d.get("crs", "EPSG:2193"), meta=d.get("meta", {}))
        for z in d["zones"]:
            city.zones[z["id"]] = Zone(**z)
        return city


def _spread_inside(xy, outline, k):
    """Up to k junctions inside the zone outline, spread out (farthest-point sampling)."""
    import numpy as np
    import shapely
    from shapely.geometry import Polygon
    inside = np.flatnonzero(shapely.contains_xy(Polygon(outline), xy[:, 0], xy[:, 1]))
    if len(inside) == 0:
        return []
    pts = xy[inside]
    centre = pts.mean(0)
    chosen = [int(np.argmin(((pts - centre) ** 2).sum(1)))]
    dmin = ((pts - pts[chosen[0]]) ** 2).sum(1)
    while len(chosen) < min(k, len(inside)):
        j = int(np.argmax(dmin))
        if dmin[j] <= 0:
            break
        chosen.append(j)
        dmin = np.minimum(dmin, ((pts - pts[j]) ** 2).sum(1))
    return [int(inside[j]) for j in chosen]
