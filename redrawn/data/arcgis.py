"""Download layers from ArcGIS Online feature services (used by Hamilton City
Council and NZTA for their open data).

Downloads every feature with paging, reprojected to NZTM2000 (EPSG:2193), and
caches the result as GeoJSON so the download only happens once.
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

HCC = "https://services1.arcgis.com/R6s0QqCMQdwKY6yp/arcgis/rest/services"
NZTA = "https://services.arcgis.com/CXBb7LAjgIIdcsPt/arcgis/rest/services"

# Hamilton City Council open data (CC BY 4.0 unless stated on the portal)
HAMILTON_LAYERS = {
    "roads": f"{HCC}/Master_Roads/FeatureServer/0",
    "road_hierarchy": f"{HCC}/RoadHierarchy20260623/FeatureServer/0",
    "traffic_counts": f"{HCC}/Hamilton%20City%20Traffic%20Counts/FeatureServer/0",
    "travel_times_am": f"{HCC}/LTP_TrafficLOS/FeatureServer/0",
    "population_sa2": f"{HCC}/PopulationCensus2023_SA2/FeatureServer/0",
    "population_sa1": f"{HCC}/NZ_Census_2023_Hamilton_SA1_LTP_selection/FeatureServer/0",
    "traffic_signals": f"{HCC}/Traffic_Signal_Site_Location/FeatureServer/0",
    "zoning": f"{HCC}/DistrictPlan_Zoning/FeatureServer/0",
    "city_boundary": f"{HCC}/CityBoundary/FeatureServer/0",
    "rivers": f"{HCC}/Rivers_and_Lakes/FeatureServer/0",
}


def _get(url: str, params: dict, tries: int = 4) -> dict:
    q = url + "?" + urllib.parse.urlencode(params)
    for k in range(tries):
        try:
            req = urllib.request.Request(q, headers={"User-Agent": "redrawn-city-planner/0.1"})
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read())
        except Exception:
            if k == tries - 1:
                raise
            time.sleep(2 * (k + 1))


def download_layer(url: str, out: str | Path, where: str = "1=1", refresh: bool = False) -> dict:
    out = Path(out)
    if out.exists() and not refresh:
        return json.loads(out.read_text())
    info = _get(url, {"f": "json"})
    page = min(int(info.get("maxRecordCount", 1000)), 2000)
    feats, offset = [], 0
    while True:
        d = _get(url + "/query", {"where": where, "outFields": "*", "outSR": 2193, "f": "geojson",
                                  "resultOffset": offset, "resultRecordCount": page})
        got = d.get("features", [])
        feats.extend(got)
        if len(got) < page and not d.get("exceededTransferLimit") and not d.get("properties", {}).get("exceededTransferLimit"):
            break
        if not got:
            break
        offset += len(got)
    gj = {"type": "FeatureCollection", "crs": "EPSG:2193", "source": url,
          "downloaded": time.strftime("%Y-%m-%d"), "features": feats}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(gj))
    return gj


def download_hamilton(folder: str | Path = "data/raw/hamilton", refresh: bool = False) -> dict[str, Path]:
    paths = {}
    for name, url in HAMILTON_LAYERS.items():
        p = Path(folder) / f"{name}.geojson"
        gj = download_layer(url, p, refresh=refresh)
        print(f"  {name:16s} {len(gj['features']):6d} features")
        paths[name] = p
    return paths
