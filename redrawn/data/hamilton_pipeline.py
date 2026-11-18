"""`python -m redrawn hamilton build|benchmark|calibrate`: the reproducible Hamilton pipeline."""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from ..core.city import City
from . import hamilton as H

RAW_CITY = H.OUT / "hamilton_2023_raw.city.json.gz"
BASELINE = H.OUT / "hamilton_2023_baseline.city.json.gz"


def _build(a):
    from .arcgis import download_hamilton
    print("Downloading Hamilton City Council open data (cached after the first time)…")
    download_hamilton(H.RAW, refresh=a.refresh)
    table = H.OUT / "zones_2023.csv"
    if not table.exists() or a.bd_zip:
        z = Path(a.bd_zip) if a.bd_zip else Path("data/raw/statsnz/business_demography_2026.zip")
        if not z.exists():
            print("Downloading Stats NZ business demography (30 MB)…")
            z.parent.mkdir(parents=True, exist_ok=True)
            urllib.request.urlretrieve(H.BD_URL, z)
        H.build_zone_table(H.RAW, z)
    if not (H.OUT / "zones_sa1_2023.csv").exists() or a.bd_zip:
        H.build_sa1_table(H.RAW)
    try:
        H.download_census()
    except OSError as e:
        print(f"Census commuter tables not downloaded ({e}); using the gravity model only.")
    city = H.build(zones="sa1")
    city.save(RAW_CITY)
    print(f"Built {city.name}: {city.totals()} -> {RAW_CITY}")
    return 0


def _benchmark(a):
    from ..sim.model import Evaluator
    from ..validate.benchmark import run_benchmark
    path = Path(a.city) if a.city else (BASELINE if BASELINE.exists() else RAW_CITY)
    city = City.load(path)
    ev = _evaluator_for(city)
    rep = run_benchmark(city, ev.run(city), H.load_all_counts(city.network), H.load_travel_times())
    out = H.OUT / "benchmark" / path.name.replace(".city.json.gz", "")
    rep.write(out)
    print(rep.markdown())
    print(f"\nWritten to {out}/")
    return 0


def _evaluator_for(city: City, gap=1e-4):
    from ..sim.model import Evaluator
    return Evaluator.for_city(city, gap)


def _calibrate(a):
    from ..validate.calibrate import calibrate, apply_params
    base = City.load(a.city or RAW_CITY)
    res = calibrate(base, H.load_all_counts(base.network), H.load_travel_times(), max_evals=a.evals)
    city, _ = apply_params(base, res.params)
    city.name = "Hamilton 2023 (calibrated baseline)"
    city.save(BASELINE)
    (H.OUT / "calibration.json").write_text(json.dumps(
        {"params": res.params, "objective": res.objective, "evaluations": res.history}, indent=1))
    print(f"Best parameters: {res.params}\nSaved {BASELINE}")
    a.city = str(BASELINE)
    return _benchmark(a)


def _capacity(a):
    """Add job capacity (from District Plan zoning) to a saved Hamilton city, in place."""
    from ..core.city import City
    path = Path(a.city) if a.city else BASELINE
    city = City.load(path)
    n = H.add_job_capacity(city)
    city.save(path)
    total = sum(z.max_jobs for z in city.zones.values() if z.max_jobs is not None)
    print(f"Job capacity set on {n} zones of {path}: {total:,.0f} jobs of room for {city.totals()['jobs']:,.0f} today")
    return 0


def main(a):
    return {"build": _build, "benchmark": _benchmark, "calibrate": _calibrate, "capacity": _capacity}[a.step](a)
