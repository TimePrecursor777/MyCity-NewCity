"""Compare optimiser plans from different seeds: are the same changes appearing?

Usage: python scripts/compare_plans.py BASELINE.city.json.gz PLAN1.city.json.gz PLAN2.city.json.gz ... [--logs LOG1 LOG2 ...]

Each plan is diffed against the baseline (zone homes and jobs moved, road lanes/speed/class
changed, roads added). Reports, for every pair of plans:
  * Jaccard overlap of the zones and roads touched
  * correlation of per-zone job and population changes, and the share of moved jobs/people
    that went the same way in both plans
With --logs (the optimise logs, one per plan, same order) it also checks each listed change has
a reason, and lists the changes so they can be compared by eye.
"""
import gzip, itertools, json, re, sys
from math import sqrt


def load(p):
    return json.load(gzip.open(p))


def diff(base, plan):
    bz = {z["id"]: z for z in base["zones"]}
    out = {"jobs": {}, "pop": {}, "roads": set(), "added": 0}
    for z in plan["zones"]:
        b = bz.get(z["id"])
        if b is None:
            continue
        dj, dp = z["jobs"] - b["jobs"], z["population"] - b["population"]
        if abs(dj) > 0.5: out["jobs"][z["id"]] = dj
        if abs(dp) > 0.5: out["pop"][z["id"]] = dp
    br = {r["id"]: r for r in base["network"]["roads"]}
    for r in plan["network"]["roads"]:
        b = br.get(r["id"])
        if b is None:
            out["added"] += 1; out["roads"].add(("new", r["id"])); continue
        if any(r.get(k) != b.get(k) for k in ("lanes", "speed_kph", "kind", "oneway", "capacity_factor")):
            out["roads"].add(("chg", r["id"]))
    return out


def jaccard(a, b):
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 1.0


def corr(a, b):
    ks = set(a) | set(b)
    if not ks: return float("nan")
    x = [a.get(k, 0) for k in ks]; y = [b.get(k, 0) for k in ks]
    mx, my = sum(x) / len(x), sum(y) / len(y)
    sx = sqrt(sum((v - mx) ** 2 for v in x)); sy = sqrt(sum((v - my) ** 2 for v in y))
    return sum((p - mx) * (q - my) for p, q in zip(x, y)) / (sx * sy) if sx and sy else float("nan")


def agree(a, b):
    """Share of the total movement (absolute) in a that is matched in the same direction by b."""
    tot = sum(abs(v) for v in a.values())
    same = sum(min(abs(v), abs(b.get(k, 0))) for k, v in a.items() if b.get(k, 0) * v > 0)
    return same / tot if tot else float("nan")


def log_plan(path):
    txt = open(path).read()
    if "\nPlan:" not in txt: return []
    items, cur = [], None
    for line in txt.split("\nPlan:")[1].splitlines():
        if line.startswith("  - "): cur = [line[4:].strip(), ""]; items.append(cur)
        elif line.startswith("      ") and cur: cur[1] = line.strip()
    return items


def main(argv):
    logs = []
    if "--logs" in argv:
        i = argv.index("--logs"); logs = argv[i + 1:]; argv = argv[:i]
    base = load(argv[0]); names = [p.split("/")[-1].replace(".city.json.gz", "") for p in argv[1:]]
    ds = [diff(base, load(p)) for p in argv[1:]]
    for n, d in zip(names, ds):
        print(f"{n}: {len(d['jobs'])} zones with job changes ({sum(abs(v) for v in d['jobs'].values()):,.0f} jobs moved), "
              f"{len(d['pop'])} zones with population changes ({sum(abs(v) for v in d['pop'].values()):,.0f} people), "
              f"{len(d['roads'])} roads changed ({d['added']} new)")
    for (i, a), (j, b) in itertools.combinations(enumerate(ds), 2):
        print(f"\n{names[i]} vs {names[j]}")
        print(f"  zones touched (jobs) Jaccard {jaccard(a['jobs'], b['jobs']):.2f}; (people) {jaccard(a['pop'], b['pop']):.2f}; roads {jaccard(a['roads'], b['roads']):.2f}")
        print(f"  correlation of job changes {corr(a['jobs'], b['jobs']):+.2f}; people {corr(a['pop'], b['pop']):+.2f}")
        print(f"  jobs moved in same direction in both: {agree(a['jobs'], b['jobs']):.0%} of {names[i]}, {agree(b['jobs'], a['jobs']):.0%} of {names[j]}")
    for n, l in zip(names, logs):
        items = log_plan(l)
        print(f"\n{n}: {len(items)} changes in log, {sum(1 for _, r in items if r)} with a reason")
        for d, r in items: print(f"  - {d}\n      {r}")


if __name__ == "__main__":
    main(sys.argv[1:])
