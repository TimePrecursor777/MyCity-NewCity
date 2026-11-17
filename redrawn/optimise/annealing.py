"""Simulated annealing optimiser.

Try a random edit, re-run the full transport model, keep the edit if the city
scores better. Sometimes keep a slightly worse edit early on (the "temperature"),
so the search can escape local dead ends. It ends at the best city found.

Every kept edit is logged with its effect on each metric, so the result explains
itself.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

import numpy as np

from ..core.changes import Change
from ..core.city import City
from ..core.registry import get, register
from ..metrics.builtin import MetricResult
from ..sim.model import Evaluator
from .objective import Objective, Score

DEFAULT_MOVES = {"lanes": 1.0, "speed": 0.6, "new_link": 0.8, "close_road": 0.5, "move_people": 1.2}
BOLD_MOVES = {**DEFAULT_MOVES, "new_arterial": 0.5, "relocate": 0.8}   # for "rebuild the city" runs


@dataclass
class Step:
    iteration: int
    change: Change
    description: str
    score_before: float
    score_after: float
    pct_change: dict[str, float]
    cost_nzd: float
    reason: str
    marginal: float | None = None   # score lost if this change were removed from the final plan


@dataclass
class OptimiseResult:
    baseline: Score
    best: Score
    kept: list[Step]                   # changes in the final city, in order
    log: list[Step] = field(default_factory=list)  # every accepted step, incl. later undone
    iterations: int = 0
    seconds: float = 0.0
    trace: list[tuple[int, float, float]] = field(default_factory=list)  # (iter, current, best)


@register("optimiser", "annealing")
class Annealing:
    def __init__(self, iterations: int = 300, t_start: float = 2.0, t_end: float = 0.02,
                 moves: dict[str, float] | None = None, seed: int = 1, prune: bool = True):
        self.iterations, self.t_start, self.t_end, self.seed = iterations, t_start, t_end, seed
        self.prune = prune
        self.move_weights = moves or dict(DEFAULT_MOVES)
        self.moves = {n: get("move", n)() for n in self.move_weights}
        self.stop_requested = False

    def run(self, city: City, objective: Objective, ev: Evaluator, progress=None) -> OptimiseResult:
        """Optimises `city` in place and returns the log."""
        rng = np.random.default_rng(self.seed)
        names = list(self.moves)
        p = np.array([self.move_weights[n] for n in names], float)
        p /= p.sum()
        t0 = time.time()
        base = objective.set_baseline(city, ev)
        cur = best = base
        applied: list[Step] = []
        best_len = 0
        log, trace = [], []
        it = 0
        for it in range(1, self.iterations + 1):
            if self.stop_requested:
                break
            T = self.t_start * (self.t_end / self.t_start) ** (it / self.iterations)
            ch = self.moves[names[rng.choice(len(names), p=p)]].propose(city, rng)
            if ch is None:
                continue
            ch.apply(city)
            cost = sum(s.cost_nzd for s in applied) + ch.cost_nzd(city)
            new = objective.score(city, ev, cost_nzd=cost)
            delta = new.total - cur.total
            if delta < 0 or rng.random() < math.exp(-delta / max(T, 1e-9)):
                step = Step(it, ch, ch.describe(city), cur.total, new.total,
                            _diff(cur, new), ch.cost_nzd(city), _reason(cur, new, ch.cost_nzd(city)))
                applied.append(step)
                log.append(step)
                cur = new
                if cur.total < best.total:
                    best, best_len = cur, len(applied)
            else:
                ch.revert(city)
            trace.append((it, cur.total, best.total))
            if progress:
                progress(it, self.iterations, cur.total, best.total)
        # roll back to the best city seen
        for s in reversed(applied[best_len:]):
            s.change.revert(city)
        kept = applied[:best_len]
        if self.prune:
            kept = self._prune(city, objective, ev, kept, progress)
        best = objective.score(city, ev, cost_nzd=sum(s.cost_nzd for s in kept))
        return OptimiseResult(base, best, kept, log, it, time.time() - t0, trace)

    def _prune(self, city, objective, ev, kept, progress=None):
        """Drop kept changes that do not earn their place, then record each survivor's
        marginal value: how much worse the final city would be without it.

        A change is only tested on its own if no later change touches the same
        road or zone, so undoing it cannot break a later one.
        """
        def touched(s):
            t = s.change.targets()
            return {("r", x) for x in t.get("roads", [])} | {("z", x) for x in t.get("zones", [])}

        cost = lambda ks: sum(s.cost_nzd for s in ks)
        cur = objective.score(city, ev, cost_nzd=cost(kept))
        k = len(kept) - 1
        while k >= 0:
            s = kept[k]
            blockers = [x for x in kept[k + 1:] if not (s.change.commutes and x.change.commutes)]
            later = set().union(*[touched(x) for x in blockers]) if blockers else set()
            if touched(s) & later:
                s.reason += " (Depends on a later change; not tested alone.)"
                k -= 1
                continue
            s.change.revert(city)
            rest = kept[:k] + kept[k + 1:]
            without = objective.score(city, ev, cost_nzd=cost(rest))
            if without.total <= cur.total:
                kept, cur = rest, without        # not worth it: leave it out
            else:
                s.change.apply(city)
                s.marginal = without.total - cur.total
                s.reason = (f"Without this change the score would be {s.marginal:.3f} worse. " + s.reason)
            k -= 1
        return kept


def _diff(a: Score, b: Score) -> dict[str, float]:
    return {n: b.pct_change[n] - a.pct_change.get(n, 0.0) for n in b.pct_change}


def _reason(a: Score, b: Score, cost: float) -> str:
    d = _diff(a, b)
    parts = []
    for n, v in sorted(d.items(), key=lambda kv: -abs(kv[1])):
        if abs(v) < 0.01:
            continue
        r: MetricResult = b.results[n]
        good = (v < 0) == (r.better == "lower")
        parts.append(f"{'+' if v > 0 else '−'}{abs(v):.2f}% {_label(n)} ({'better' if good else 'worse'})")
    money = f" Cost ${cost/1e6:,.2f}M." if cost else ""
    verdict = "Improves the overall score" if b.total < a.total else "When first tried it scored slightly worse but was kept to explore"
    return f"{verdict} by {abs(b.total - a.total):.3f}: " + (", ".join(parts[:4]) or "no measurable effect") + "." + money


def _label(n: str) -> str:
    from ..core.registry import available
    m = available("metric").get(n)
    return getattr(m, "label", n).lower() if m else n
