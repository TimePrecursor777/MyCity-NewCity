import copy
import json

import numpy as np

from redrawn.core.changes import SetLanes, AddRoad, RemoveRoad, MovePeople, SetSpeed
from redrawn.core.city import City, Zone
from redrawn.core.network import Network
from redrawn.demand.gravity import GravityDemand
from redrawn.sim.model import Evaluator


def two_route_city(demand_people=10_000):
    """A and B joined by a fast narrow route and a slow wide route."""
    net = Network()
    a = net.add_node(0, 0).id; b = net.add_node(10_000, 0).id
    m1 = net.add_node(5_000, 1_000).id; m2 = net.add_node(5_000, -3_000).id
    net.add_road(a, m1, kind="arterial", lanes=1, speed_kph=60, oneway=True)
    net.add_road(m1, b, kind="arterial", lanes=1, speed_kph=60, oneway=True)
    net.add_road(a, m2, kind="arterial", lanes=2, speed_kph=60, oneway=True)
    net.add_road(m2, b, kind="arterial", lanes=2, speed_kph=60, oneway=True)
    net.add_road(b, a, kind="arterial", lanes=1, speed_kph=60, oneway=True, length_m=10_000)
    city = City("two routes", net)
    city.zones[0] = Zone(0, "A", -50, 0, 1e6, population=demand_people, jobs=0)
    city.zones[1] = Zone(1, "B", 10_050, 0, 1e6, population=0, jobs=5_000)
    city.connect_zones(max_connectors=1)
    return city


def test_equilibrium_equalises_route_times():
    city = two_route_city()
    run = Evaluator().run(city)
    a = run.assignment
    assert a.gap < 1e-4
    cn = run.cn
    t = {}
    for rid in (0, 2):  # first leg of each route; legs are symmetric
        arc = int(np.flatnonzero(cn.road_id == rid)[0])
        t[rid] = a.time[arc] * 2
        assert a.flow[arc] > 0, "both routes should be used"
    assert abs(t[0] - t[2]) / t[0] < 0.01


def test_gravity_is_doubly_constrained(small_city):
    ev = Evaluator()
    run = ev.run(small_city)
    od = run.demand.od
    g = GravityDemand()
    P = np.array([small_city.zones[z].population for z in run.zone_ids]) * g.trip_rate * g.car_share
    assert np.allclose(od.sum(1), P, rtol=1e-3)
    assert np.allclose(od.sum(), P.sum(), rtol=1e-6)


def test_changes_roundtrip(small_city):
    before = json.dumps(small_city.network.to_dict(), sort_keys=True)
    zones_before = {z.id: (z.population, z.jobs) for z in small_city.zones.values()}
    rid = next(r.id for r in small_city.network.roads.values() if r.kind == "local")
    nodes = [n.id for n in small_city.network.nodes.values() if n.kind == "junction"][:2]
    chs = [SetLanes(road_id=rid, lanes=2), SetSpeed(road_id=rid, speed_kph=30), AddRoad(u=nodes[0], v=nodes[1]),
           RemoveRoad(road_id=rid), MovePeople(src=0, dst=1, amount=100)]
    for c in chs:
        c.apply(small_city)
    for c in reversed(chs):
        c.revert(small_city)
    assert json.dumps(small_city.network.to_dict(), sort_keys=True) == before
    assert {z.id: (z.population, z.jobs) for z in small_city.zones.values()} == zones_before


def test_no_through_traffic_via_centroids():
    city = two_route_city()
    run = Evaluator().run(city)
    cn = run.cn
    # arcs leaving a centroid may only carry that centroid's own trips
    cent = {city.zones[z].centroid_node for z in city.zones}
    out_flow = sum(run.assignment.flow[k] for k in range(len(cn.tail))
                   if int(cn.node_ids[cn.tail[k]]) in cent)
    assert abs(out_flow - run.demand.od.sum()) < 1e-6


def test_save_load(tmp_path, small_city):
    p = tmp_path / "c.city.json.gz"
    small_city.save(p)
    c2 = City.load(p)
    assert c2.totals() == small_city.totals()
