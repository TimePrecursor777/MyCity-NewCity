"""OpenStreetMap conflation, roundabout delay and through traffic."""
import numpy as np

from redrawn.core.city import City, Zone
from redrawn.core.network import Network
from redrawn.data.conflate import add_missing_roads, osm_lanes_per_direction, split_road
from redrawn.demand.gravity import GravityDemand


def test_osm_lanes():
    assert osm_lanes_per_direction({"highway": "primary", "lanes": "4"}) == 2
    assert osm_lanes_per_direction({"highway": "primary", "lanes": "5", "lanes:both_ways": "1"}) == 2
    assert osm_lanes_per_direction({"highway": "primary", "oneway": "yes", "lanes": "3"}) == 3
    assert osm_lanes_per_direction({"highway": "primary", "lanes:forward": "2", "lanes:backward": "1"}) == 2
    assert osm_lanes_per_direction({"highway": "primary"}) is None


def _line_net():
    net = Network()
    a = net.add_node(0, 0).id; b = net.add_node(1000, 0).id
    net.add_road(a, b, kind="arterial", name="Main Road", geom=[[0, 0], [1000, 0]])
    return net


def test_split_road():
    net = _line_net()
    mid = split_road(net, 0, 400, 3)
    assert len(net.roads) == 2 and abs(net.nodes[mid].x - 400) < 1e-6
    assert sorted(round(r.length_m) for r in net.roads.values()) == [400, 600]
    assert split_road(net, max(net.roads), 998, 0) in (r.v for r in net.roads.values())   # near an end: reuse it


def test_add_missing_roads_joins_only_where_osm_does():
    net = _line_net()
    xy = {1: (0, 2), 2: (500, 2), 3: (1000, 2), 4: (500, 600), 5: (300, -300), 6: (300, 300)}
    data = {"elements": [
        {"type": "way", "id": 10, "nodes": [1, 2, 3], "tags": {"highway": "primary", "name": "Main Road"}},  # exists
        {"type": "way", "id": 11, "nodes": [2, 4], "tags": {"highway": "residential", "name": "New Street"}},  # new
        {"type": "way", "id": 12, "nodes": [5, 6], "tags": {"highway": "residential", "name": "Bridge Street",
                                                             "bridge": "yes"}},   # crosses without a junction
    ]}
    rep = add_missing_roads(net, data, xy=xy)
    assert rep["added_roads"] == 2
    new = next(r for r in net.roads.values() if r.name == "New Street")
    joined = new.u if net.nodes[new.u].y < 10 else new.v
    assert sum(joined in (r.u, r.v) for r in net.roads.values() if r.name == "Main Road") == 2   # Main Road split there
    bridge = next(r for r in net.roads.values() if r.name == "Bridge Street")
    main_nodes = {n for r in net.roads.values() if r.name == "Main Road" for n in (r.u, r.v)}
    assert bridge.u not in main_nodes and bridge.v not in main_nodes


def test_roundabout_delay_charged_once():
    net = Network()
    for k, (x, y) in enumerate([(0, 0), (100, 0), (110, 0), (210, 0)]):
        net.add_node(x, y)
    for n in (1, 2):
        net.nodes[n].control, net.nodes[n].delay_s, net.nodes[n].group = "roundabout", 10.0, 0
    net.add_road(0, 1, kind="local", speed_kph=36); net.add_road(1, 2, kind="local", speed_kph=36)
    net.add_road(2, 3, kind="local", speed_kph=36)
    cn = net.compile()
    fwd = {(int(t), int(h)): f for t, h, f in zip(cn.tail, cn.head, cn.fft)}
    assert abs(fwd[(0, 1)] - (100 / 10 + 10)) < 1e-9     # entering: delay
    assert abs(fwd[(1, 2)] - 10 / 10) < 1e-9             # inside the roundabout: none


def test_through_traffic_between_far_gateways():
    net = Network()
    for x in (0, 8000, 12000, 20000):
        net.add_node(x, 0)
    for k in range(3):
        net.add_road(k, k + 1, kind="arterial")
    c = City("t", net)
    c.zones[0] = Zone(0, "in", 8000, 0, 1e6, population=1000, jobs=500)
    c.zones[3] = Zone(3, "in2", 12000, 0, 1e6, population=1000, jobs=500)
    c.zones[1] = Zone(1, "A", 0, 0, 1.0, kind="external", ext_in=100, ext_out=100, code="SH")
    c.zones[2] = Zone(2, "B", 20000, 0, 1.0, kind="external", ext_in=100, ext_out=100, code="SH")
    c.connect_zones(max_connectors=1)
    cost = np.full((4, 4), 10.0)
    od = GravityDemand(trip_rate=0.2, car_share=1.0, through_share=0.5).run(c, cost, [0, 1, 2, 3]).od
    assert abs(od[1, 2] - 50) < 1e-6 and abs(od[2, 1] - 50) < 1e-6
    assert abs(od[1].sum() - 100) < 1e-3                  # gateway still sends its counted traffic
    assert abs(od[:, 2].sum() - 100) < 1e-3               # and receives it


def test_repair_traps_links_one_way_dead_end():
    from redrawn.data.conflate import repair_traps
    net = Network()
    for x, y in [(0, 0), (500, 0), (1000, 0), (1100, 20), (1300, 0)]:
        net.add_node(x, y)
    net.add_road(0, 1, kind="arterial"); net.add_road(1, 2, kind="arterial"); net.add_road(2, 4, kind="arterial")
    net.add_road(1, 3, kind="motorway", oneway=True)          # one-way carriageway that stops short
    assert repair_traps(net) == 1
    link = max(net.roads.values(), key=lambda r: r.id)
    assert link.u == 3 and link.oneway and link.v == 4        # onward, in the direction of travel


def test_reverse_share_keeps_total():
    net = Network()
    for x in (0, 3000):
        net.add_node(x, 0)
    net.add_road(0, 1, kind="arterial")
    c = City("t", net)
    c.zones[0] = Zone(0, "home", 0, 0, 1e6, population=1000, jobs=0)
    c.zones[1] = Zone(1, "work", 3000, 0, 1e6, population=0, jobs=1000)
    c.connect_zones(max_connectors=1)
    cost = np.full((2, 2), 5.0)
    one = GravityDemand(trip_rate=0.2, car_share=1.0).run(c, cost, [0, 1]).od
    two = GravityDemand(trip_rate=0.2, car_share=1.0, reverse_share=0.25).run(c, cost, [0, 1]).od
    assert abs(one.sum() - two.sum()) < 1e-6 and abs(two[1, 0] - 0.25 * one[0, 1]) < 1e-6


def _grid_city(river_x=None):
    net = Network()
    ids = {}
    for i in range(7):
        for j in range(2):
            ids[i, j] = net.add_node(i * 700.0, j * 2000.0).id
    for j in range(2):
        for i in range(6):
            if (i, j) != (3, 1):              # a gap: the two sides are far apart by road
                net.add_road(ids[i, j], ids[i + 1, j], kind="arterial")
    net.add_road(ids[0, 0], ids[0, 1], kind="arterial")
    c = City("t", net)
    if river_x is not None:
        c.meta["barriers"] = [[[river_x, -100.0], [river_x, 2100.0]]]
    return c


def test_new_arterial_proposed_and_blocked_by_river():
    import numpy as np
    from redrawn.optimise.moves import NewArterialMove
    mv = NewArterialMove(min_m=1500, max_m=3000, detour_ratio=1.2)
    got = [mv.propose(_grid_city(), np.random.default_rng(k)) for k in range(40)]
    assert any(g is not None and g.kind == "arterial" for g in got)
    # a river across the whole map: no new road may join the two banks
    blocked = [mv.propose(_grid_city(river_x=2000.0), np.random.default_rng(k)) for k in range(40)]
    c = _grid_city(river_x=2000.0)
    for g in blocked:
        if g is not None:
            a, b = c.network.nodes[g.u], c.network.nodes[g.v]
            assert (a.x - 2000.0) * (b.x - 2000.0) > 0
