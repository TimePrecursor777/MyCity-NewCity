from redrawn.core.changes import Roadworks
from redrawn.optimise.annealing import Annealing
from redrawn.optimise.objective import Objective
from redrawn.sim.clock import DaySimulation
from redrawn.sim.model import Evaluator


def test_roadworks_add_delay_only_while_active(small_city):
    ev = Evaluator(sim_kw={"gap_tol": 1e-3})
    base = ev.run(small_city)
    flows = base.road_values(base.assignment.flow, "sum")
    rid = max((r for r in flows if small_city.network.roads[r].kind != "connector"), key=flows.get)
    rw = Roadworks(road_id=rid, capacity_factor=0.2, start_h=8, end_h=9)
    day = DaySimulation(ev, [rw], hours=range(7, 11)).run(small_city)
    clean = DaySimulation(ev, [], hours=range(7, 11)).run(small_city)
    assert day.at(8).vehicle_hours > clean.at(8).vehicle_hours * 1.001
    assert abs(day.at(10).vehicle_hours - clean.at(10).vehicle_hours) < 1e-6 * clean.at(10).vehicle_hours + 1e-9
    assert small_city.network.roads[rid].capacity_factor == 1.0   # reverted


def test_annealing_never_ends_worse_and_score_matches(small_city):
    ev = Evaluator(sim_kw={"gap_tol": 1e-3})
    obj = Objective()
    res = Annealing(iterations=12, seed=3).run(small_city, obj, ev)
    assert res.best.total <= 1e-9
    again = obj.score(small_city, ev, cost_nzd=sum(s.cost_nzd for s in res.kept))
    assert abs(again.total - res.best.total) < 1e-9
    for s in res.kept:
        assert s.reason


def test_rebuild_metrics_respond_to_moving_people(small_city):
    from redrawn.core.changes import MovePeople
    from redrawn.core.registry import get
    from redrawn.sim.model import Evaluator
    ev = Evaluator.for_city(small_city, 1e-2)
    names = ("compactness", "balance", "trip_length")
    before = {n: get("metric", n)().evaluate(small_city, ev).value for n in names}
    assert all(v > 0 for v in before.values())
    # putting homes where the jobs are makes the city more mixed and trips shorter
    zs = sorted((z for z in small_city.zones.values() if z.kind != "external"), key=lambda z: z.jobs)
    src, dst = zs[0], zs[-1]
    if src.population > 20:
        MovePeople(src=src.id, dst=dst.id, amount=src.population * 0.5, what="population").apply(small_city)
        after = get("metric", "balance")().evaluate(small_city, ev).value
        assert after != before["balance"]


def test_parallel_and_resume(small_city, tmp_path):
    """Parallel attempts end no worse than the start; a checkpoint resumes to the same finish."""
    import copy
    ck = str(tmp_path / "ck.pkl")
    c1 = copy.deepcopy(small_city)
    r1 = Annealing(iterations=8, seed=3, workers=2, checkpoint=ck, checkpoint_every=2).run(
        c1, Objective(), Evaluator.for_city(c1, 1e-2))
    assert r1.best.total <= 1e-9 and r1.iterations == 8
    # resuming a finished run does no more work and reproduces the same plan
    c2 = copy.deepcopy(small_city)
    r2 = Annealing(iterations=8, seed=3, workers=2, checkpoint=ck, resume=True).run(
        c2, Objective(), Evaluator.for_city(c2, 1e-2))
    assert [s.description for s in r2.kept] == [s.description for s in r1.kept]
    assert abs(r2.best.total - r1.best.total) < 1e-6


def test_resume_midway_matches_uninterrupted(small_city, tmp_path):
    import copy
    ck = str(tmp_path / "ck.pkl")
    full = copy.deepcopy(small_city)
    r_full = Annealing(iterations=10, seed=5).run(full, Objective(), Evaluator.for_city(full, 1e-2))
    c1 = copy.deepcopy(small_city)
    opt = Annealing(iterations=10, seed=5, checkpoint=ck, checkpoint_every=2)
    opt.run(c1, Objective(), Evaluator.for_city(c1, 1e-2),
            progress=lambda i, n, c, b: setattr(opt, "stop_requested", i >= 4))
    c2 = copy.deepcopy(small_city)
    r2 = Annealing(iterations=10, seed=5, checkpoint=ck, resume=True).run(
        c2, Objective(), Evaluator.for_city(c2, 1e-2))
    assert [s.description for s in r2.kept] == [s.description for s in r_full.kept]
    assert abs(r2.best.total - r_full.best.total) < 1e-6


def test_parallel_prune_and_verify(small_city):
    ev = Evaluator(sim_kw={"gap_tol": 1e-2})
    obj = Objective()
    res = Annealing(iterations=16, seed=3, workers=3).run(
        small_city, obj, ev, verify_ev=Evaluator(sim_kw={"gap_tol": 1e-3}))
    tight_ev = Evaluator(sim_kw={"gap_tol": 1e-3})
    tight = Annealing._tight(small_city, obj, tight_ev, res.kept)
    again = tight.score(small_city, tight_ev, cost_nzd=sum(s.cost_nzd for s in res.kept))
    assert abs(again.total - res.best.total) < 1e-9          # city matches the reported plan
    assert res.best.total <= 1e-9 and res.verified is res.best
    assert res.search_best is not None


def test_job_capacity_limits_moves_and_metric(small_city):
    import numpy as np
    from redrawn.metrics.builtin import JobsOverCapacity
    from redrawn.optimise.moves import MovePeopleMove
    zs = [z for z in small_city.zones.values() if z.kind != "external"]
    for z in zs:
        z.jobs = max(z.jobs, 100.0)
        z.max_jobs = z.jobs + 5.0
    assert JobsOverCapacity().evaluate(small_city, None).value == 0
    zs[0].jobs = zs[0].max_jobs + 50
    assert JobsOverCapacity().evaluate(small_city, None).value == 50
    zs[0].jobs = zs[0].max_jobs
    mv = MovePeopleMove(jobs_prob=1.0)
    rng = np.random.default_rng(0)
    for _ in range(50):
        ch = mv.propose(small_city, rng)
        assert ch is None or small_city.zones[ch.dst].jobs + ch.amount <= small_city.zones[ch.dst].max_jobs


def test_district_move_conserves_totals_and_reverts(small_city):
    import numpy as np
    from redrawn.optimise.moves import DistrictMove, districts
    ds = districts(small_city, size_m=500, min_zones=1)
    assert len(ds) >= 2
    mv = DistrictMove()
    mv._cache = ((id(small_city), len(small_city.zones)), ds)
    rng = np.random.default_rng(1)
    ch = next((c for c in (mv.propose(small_city, rng) for _ in range(200)) if c), None)
    assert ch is not None and ch.amount > 0
    before = {z.id: (z.population, z.jobs) for z in small_city.zones.values()}
    ch.apply(small_city)
    assert abs(sum(z.population + z.jobs for z in small_city.zones.values()) - sum(a + b for a, b in before.values())) < 1e-6
    ch.revert(small_city)
    assert {z.id: (z.population, z.jobs) for z in small_city.zones.values()} == before


def test_guided_moves_rank_and_repeat(small_city):
    """Guided moves propose from a short ranked list, so different seeds repeat the same changes."""
    import numpy as np
    from redrawn.optimise.moves import GuidedDistrictMove, GuidedLinkMove, districts
    from redrawn.optimise.objective import Objective, REBUILD_WEIGHTS
    from redrawn.sim.model import Evaluator
    obj = Objective(weights=dict(REBUILD_WEIGHTS))
    obj.set_baseline(small_city, Evaluator.for_city(small_city, 1e-2))
    mv = GuidedDistrictMove()
    mv.bind(obj)
    mv._cache = ((id(small_city), len(small_city.zones)), districts(small_city, size_m=500, min_zones=1))
    picks = set()
    for seed in range(12):
        ch = mv.propose(small_city, np.random.default_rng(seed))
        if ch is not None:
            picks.add((ch.what, ch.src_name, ch.dst_name, ch.amount))
    assert picks and len(picks) <= 8 * 2          # at most the shortlists (8 homes + 8 jobs)
    ranked = mv._ranked[1]
    assert ranked["jobs"] == sorted(ranked["jobs"], key=lambda t: t[0])
    before = {z.id: (z.population, z.jobs) for z in small_city.zones.values()}
    ch = ranked["jobs"][0][1]
    ch.apply(small_city); ch.revert(small_city)
    assert {z.id: (z.population, z.jobs) for z in small_city.zones.values()} == before
    link = GuidedLinkMove()
    link.min_m, link.max_m = 50, 5000
    ch = link.propose(small_city, np.random.default_rng(0))   # may be None on a well-connected toy city
    assert ch is None or ch.u != ch.v
