"""A synthetic test city, so everything can run without downloading data.

"River Town": about 16 x 16 km, with a river from south-east to north,
four bridges, an arterial grid every 1.2 km, local streets every 300 m, a ring
expressway, and a job-heavy centre on the west bank. It is loosely shaped like
Hamilton but is NOT real data. Use it for testing and learning the tool.
"""
from __future__ import annotations

import math

import numpy as np

from ..core.city import City, Zone
from ..core.network import Network
from ..core.registry import register


def _river_x(y: float, size: float) -> float:
    """River centreline x at height y (wiggles like the Waikato)."""
    t = y / size
    return size * (0.55 + 0.18 * (1 - t) - 0.08 * math.sin(t * 5.0))


@register("importer", "synthetic")
def build(size_m: float = 12_000, street_m: float = 400, arterial_every: int = 3,
          zone_m: float = 1_600, seed: int = 7, population: float = 190_000, jobs: float = 95_000) -> City:
    rng = np.random.default_rng(seed)
    net = Network()
    n = int(size_m // street_m) + 1
    grid: dict[tuple[int, int], int] = {}
    bridges_rows = {int(n * f) for f in (0.2, 0.42, 0.6, 0.85)}

    def side(i, j):
        x, y = i * street_m, j * street_m
        return x < _river_x(y, size_m)

    for i in range(n):
        for j in range(n):
            x, y = i * street_m, j * street_m
            if abs(x - _river_x(y, size_m)) < street_m * 0.45:
                continue  # in the river
            grid[(i, j)] = net.add_node(x + rng.normal(0, 15), y + rng.normal(0, 15)).id

    def add(a, b, kind):
        if a in grid and b in grid:
            net.add_road(grid[a], grid[b], kind=kind, name=f"{kind.title()} {a[0]}-{a[1]}")

    for (i, j) in list(grid):
        for (di, dj) in ((1, 0), (0, 1)):
            b = (i + di, j + dj)
            if b not in grid:
                continue
            if side(i, j) != side(*b):
                continue   # never cross the river except at bridges
            art = (dj == 0 and j % arterial_every == 0) or (di == 0 and i % arterial_every == 0)
            add((i, j), b, "arterial" if art else "local")

    # bridges: connect across the river on chosen rows
    for j in sorted(bridges_rows):
        row = sorted(i for (i, jj) in grid if jj == j)
        for a, b in zip(row[:-1], row[1:]):
            if b - a > 1 and side(a, j) != side(b, j):
                r = net.add_road(grid[(a, j)], grid[(b, j)], kind="arterial", name=f"Bridge {len(net.roads)}")
                r.protected = False

    # ring expressway around the outside (east side, like the Waikato Expressway)
    ring = [(n - 1, j) for j in range(0, n, 3)] + [(i, n - 1) for i in range(n - 1, n // 2, -3)]
    ring = [p for p in ring if p in grid]
    for a, b in zip(ring[:-1], ring[1:]):
        r = net.add_road(grid[a], grid[b], kind="motorway", name="Expressway", protected=True)

    city = City("River Town (synthetic)", net, meta={"synthetic": True})
    # river as a barrier polyline for new-link checks
    city.meta["barriers"] = [[(_river_x(y, size_m), y) for y in np.linspace(0, size_m, 40)]]

    # zones on a coarse grid. Jobs concentrate in the centre (west bank), people spread out.
    cx, cy = size_m * 0.48, size_m * 0.5
    k = int(size_m // zone_m)
    zid = 0
    pop_w, job_w, zs = [], [], []
    for a in range(k):
        for b in range(k):
            x, y = (a + 0.5) * zone_m, (b + 0.5) * zone_m
            if abs(x - _river_x(y, size_m)) < zone_m * 0.3:
                x += zone_m * 0.35 * (1 if x > _river_x(y, size_m) else -1)
            d = math.hypot(x - cx, y - cy) / 1000
            pop_w.append(math.exp(-d / 4.0) * rng.uniform(0.6, 1.4))
            job_w.append(math.exp(-d / 1.3) * rng.uniform(0.5, 1.5) + 0.03)
            zs.append(Zone(zid, f"Zone {chr(65 + a)}{b + 1}", x, y, zone_m ** 2,
                           land_use="commercial" if d < 1.5 else "residential", source="synthetic"))
            zid += 1
    pw, jw = np.array(pop_w), np.array(job_w)
    for z, p, j in zip(zs, pw / pw.sum() * population, jw / jw.sum() * jobs):
        z.population, z.jobs = float(round(p)), float(round(j))
        city.zones[z.id] = z
    city.connect_zones()
    return city
