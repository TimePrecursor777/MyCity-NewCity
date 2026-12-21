"""Build a consensus plan from several seeds' plans and score it at full accuracy.

Usage: python scripts/consensus_plan.py BASELINE.city.json.gz OUT.city.json.gz PLAN1.city.json.gz PLAN2.city.json.gz ... [--min-seeds N] [--no-score]

For every zone, a change in homes (or jobs) is kept only if at least N plans (default: a majority)
moved it in the same direction. The kept change is the average over the plans that agree. Movers
in and out are then rescaled to the same total so people and jobs are conserved. The result is
scored with the rebuild objective at full accuracy against the baseline, so it can be compared with
the single-seed plans' scores. Prints what was kept and writes OUT plus OUT.consensus.json.
"""
import json, sys


def combine(base, cities, k, shrink=True):
    """Apply to `base` the zone changes at least k of `cities` agree on; return them.
    shrink=True scales each change by the share of plans that agree."""
    kept = {}
    for what in ("population", "jobs"):
        deltas = {}
        for c in cities:
            for z in c.zones.values():
                d = getattr(z, what) - getattr(base.zones[z.id], what)
                if abs(d) > 0.5:
                    deltas.setdefault(z.id, []).append(d)
        agreed = {}
        for zid, ds in deltas.items():
            for sign in (1, -1):
                same = [d for d in ds if d * sign > 0]
                if len(same) >= k:
                    agreed[zid] = sum(same) / (len(cities) if shrink else len(same))
        up = sum(v for v in agreed.values() if v > 0)
        down = -sum(v for v in agreed.values() if v < 0)
        if up > 0 and down > 0:
            m = min(up, down)
            agreed = {z: v * (m / up if v > 0 else m / down) for z, v in agreed.items()}
        else:
            agreed = {}
        kept[what] = agreed
        for zid, v in agreed.items():
            z = base.zones[zid]
            setattr(z, what, getattr(z, what) + v)
    base.touch_zones() if hasattr(base, "touch_zones") else None
    return kept


def main(argv):
    min_seeds = None
    score = True
    if "--min-seeds" in argv:
        i = argv.index("--min-seeds"); min_seeds = int(argv[i + 1]); argv = argv[:i] + argv[i + 2:]
    if "--no-score" in argv:
        score = False; argv.remove("--no-score")
    base_path, out, plans = argv[0], argv[1], argv[2:]
    from redrawn.core.registry import load_builtins; load_builtins()
    from redrawn.core.city import City
    base = City.load(base_path)
    cities = [City.load(p) for p in plans]
    k = min_seeds or (len(plans) // 2 + 1)
    kept = combine(base, cities, k)
    for what, a in kept.items():
        print(f"{what}: {len(a)} zones kept (need {k} of {len(plans)} plans to agree), "
              f"{sum(abs(v) for v in a.values()) / 2:,.0f} moved")
    res = {"min_seeds": k, "plans": plans, "kept": {w: {str(z): round(v, 1) for z, v in a.items()} for w, a in kept.items()}}
    if score:
        from redrawn.optimise.objective import Objective, REBUILD_WEIGHTS
        from redrawn.sim.model import Evaluator
        orig = City.load(base_path)
        obj = Objective(weights=dict(REBUILD_WEIGHTS))
        ev = Evaluator.for_city(orig)
        obj.set_baseline(orig, ev)
        s = obj.score(base, ev, cost_nzd=0.0)
        res["score"] = s.total
        print(f"consensus plan score at full accuracy: {s.total:.3f} (single-seed plans: see their logs)")
    base.save(out)
    json.dump(res, open(out.replace(".city.json.gz", "") + ".consensus.json", "w"), indent=1)


if __name__ == "__main__":
    main(sys.argv[1:])
