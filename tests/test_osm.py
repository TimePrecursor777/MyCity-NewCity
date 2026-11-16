from redrawn.data.osm import parse_overpass


def test_parse_splits_at_junctions_and_reads_tags():
    # a cross: way 1 runs west-east through node 3, way 2 runs south-north through node 3
    nodes = {1: (175.27, -37.79), 2: (175.275, -37.79), 3: (175.28, -37.79), 4: (175.29, -37.79),
             5: (175.28, -37.80), 6: (175.28, -37.78)}
    els = [{"type": "node", "id": i, "lon": lo, "lat": la} for i, (lo, la) in nodes.items()]
    els.append({"type": "way", "id": 101, "nodes": [1, 2, 3, 4],
                "tags": {"highway": "primary", "name": "Victoria Street", "lanes": "4", "maxspeed": "50"}})
    els.append({"type": "way", "id": 102, "nodes": [5, 3, 6],
                "tags": {"highway": "residential", "oneway": "yes"}})
    net = parse_overpass({"elements": els})
    assert len(net.roads) == 4                      # each way split at node 3
    vic = [r for r in net.roads.values() if r.name == "Victoria Street"]
    assert all(r.lanes == 2 and r.kind == "arterial" and not r.oneway for r in vic)
    assert sum(r.length_m for r in vic) > 1500      # ~1.76 km in NZTM metres
    res = [r for r in net.roads.values() if r.kind == "local"]
    assert all(r.oneway for r in res)
    assert all(r.source.startswith("osm:way/") for r in net.roads.values())
