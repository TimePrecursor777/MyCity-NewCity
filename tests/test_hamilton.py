import io
import json
import math
import zipfile

import numpy as np

from redrawn.core.city import City, Zone
from redrawn.core.network import Network
from redrawn.data import hamilton as H
from redrawn.validate.benchmark import geh


def _write(folder, name, feats):
    (folder / f"{name}.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": feats}))


def _line(coords, cls="Local Road", name="A Street", speed="50km", id_=1):
    return {"type": "Feature", "geometry": {"type": "LineString", "coordinates": coords},
            "properties": {"RoadClassification": cls, "RoadName": name, "SpeedLimit": speed, "ID": id_}}


def test_network_joins_at_ends_not_at_overpasses(tmp_path):
    x0, y0 = 1_800_000.0, 5_815_000.0
    feats = [
        _line([[x0, y0], [x0 + 500, y0]], name="Main Road", cls="Major Arterial Road", id_=1),
        _line([[x0 + 500, y0], [x0 + 1000, y0]], name="Main Road", cls="Major Arterial Road", id_=2),
        _line([[x0 + 500.6, y0], [x0 + 500, y0 + 400]], name="Side Street", id_=3),          # joins (0.6 m)
        _line([[x0 + 750, y0 - 300], [x0 + 750, y0 + 300]], name="Bridge Road", id_=4),       # crosses, no shared end
        _line([[x0 + 1002, y0], [x0 + 1300, y0]], name="Main Road", cls="Major Arterial Road", id_=5),  # 2 m gap
        _line([[x0 + 700, y0 + 300], [x0 + 750, y0 + 300]], name="Link", id_=6),              # joins bridge end
        _line([[x0 + 700, y0 + 300], [x0 + 500, y0 + 400]], name="Link", id_=7),
    ]
    _write(tmp_path, "roads", feats)
    boundary = {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [[
        [x0 - 100, y0 - 500], [x0 + 1400, y0 - 500], [x0 + 1400, y0 + 500], [x0 - 100, y0 + 500], [x0 - 100, y0 - 500]]]}}
    _write(tmp_path, "city_boundary", [boundary])
    net = H.build_network(tmp_path, buffer_m=100)
    by_src = {r.source.split("/")[-1]: r for r in net.roads.values()}
    assert by_src["1"].v == by_src["2"].u == by_src["3"].u          # snapped junction
    assert by_src["2"].v == by_src["5"].u                           # small gap closed
    bridge = by_src["4"]
    main_nodes = {by_src[k].u for k in "125"} | {by_src[k].v for k in "125"}
    assert bridge.u not in main_nodes and bridge.v not in main_nodes  # overpass stays separate
    assert by_src["1"].kind == "arterial" and by_src["1"].lanes == 2 and by_src["1"].speed_kph == 50


def test_geh_reference_values():
    assert geh(100, 100) == 0
    assert math.isclose(float(geh(150, 100)), math.sqrt(20), rel_tol=1e-9)


def test_extract_jobs_reads_totals_for_year(tmp_path):
    csv = ("anzsic06,Area,year,geo_count,ec_count\n"
           "Total,A178800,2023,10,1200\nTotal,A178800,2022,10,1100\nG,A178800,2023,3,300\n"
           "Total,A999999,2023,5,50\nTotal,T001,2023,5,50\n")
    z = tmp_path / "bd.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("data.csv", csv)
    assert H.extract_jobs(z, {"178800"}, 2023) == {"178800": 1200.0}


def test_zone_connectors_spread_inside_zone():
    net = Network()
    for i in range(5):
        for j in range(5):
            net.add_node(i * 100, j * 100)
    for i in range(5):
        for j in range(5):
            k = i * 5 + j
            if i < 4: net.add_road(k, k + 5)
            if j < 4: net.add_road(k, k + 1)
    city = City("grid", net)
    city.zones[0] = Zone(0, "Z", 200, 200, 1e5, population=100,
                         geom=[[-50, -50], [450, -50], [450, 450], [-50, 450], [-50, -50]])
    city.connect_zones(max_connectors=4)
    conns = [r for r in net.roads.values() if r.kind == "connector"]
    pts = np.array([[net.nodes[r.v].x, net.nodes[r.v].y] for r in conns])
    assert len(conns) == 4
    # spread out: farthest-point sampling reaches the corners, not just the middle
    assert np.ptp(pts[:, 0]) >= 300 and np.ptp(pts[:, 1]) >= 300


def test_signal_delay_added_to_entering_arcs():
    net = Network()
    a, b, c = net.add_node(0, 0).id, net.add_node(500, 0).id, net.add_node(1000, 0).id
    net.add_road(a, b, kind="local", speed_kph=36)   # 10 m/s -> 50 s
    net.add_road(b, c, kind="local", speed_kph=36)
    net.nodes[b].delay_s = 20
    cn = net.compile()
    into_b = [k for k in range(len(cn.tail)) if cn.head[k] == cn.node_index[b]]
    out_b = [k for k in range(len(cn.tail)) if cn.tail[k] == cn.node_index[b] and cn.head[k] == cn.node_index[c]]
    assert all(math.isclose(cn.fft[k], 70) for k in into_b)
    assert all(math.isclose(cn.fft[k], 50) for k in out_b)
