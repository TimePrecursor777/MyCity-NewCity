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
