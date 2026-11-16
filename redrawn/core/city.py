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
    source: str = "estimate"          # where the numbers came from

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
        net = self.network
        junctions = [n for n in net.nodes.values() if n.kind == "junction" and _has_drive(net, n.id)]
        for z in self.zones.values():
            if z.centroid_node is not None and z.centroid_node in net.nodes:
                continue
            c = net.add_node(z.x, z.y, kind="centroid")
            z.centroid_node = c.id
            near = sorted(junctions, key=lambda n: (n.x - z.x) ** 2 + (n.y - z.y) ** 2)[:max_connectors]
            for n in near:
                d = math.hypot(n.x - z.x, n.y - z.y)
                net.add_road(c.id, n.id, kind="connector", length_m=max(d, 50.0), protected=True)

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


def _has_drive(net: Network, nid: int) -> bool:
    for r in net.roads.values():
        if (r.u == nid or r.v == nid) and r.drive and r.kind != "connector":
            return True
    return False
