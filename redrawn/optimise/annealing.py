"""Simulated annealing optimiser.

Try a random edit, re-run the full transport model, keep the edit if the city
scores better. Sometimes keep a slightly worse edit early on (the "temperature"),
so the search can escape local dead ends. It ends at the best city found.

Every kept edit is logged with its effect on each metric, so the result explains
itself.
"""
from __future__ import annotations

import math
import multiprocessing as mp
import os
import pickle
import time
from dataclasses import dataclass, field

import numpy as np

from ..core import parallel
from ..core.changes import Change
from ..core.city import City
from ..core.registry import get, register
from ..metrics.builtin import MetricResult
from ..sim.model import Evaluator
from .objective import Objective, Score

DEFAULT_MOVES = {"lanes": 1.0, "speed": 0.6, "new_link": 0.8, "close_road": 0.5, "move_people": 1.2}
DISTRICT_MOVES = {"district": 3.0, "lanes": 0.5, "speed": 0.4, "new_link": 0.3, "close_road": 0.2}   # plan whole districts
GUIDED_MOVES = {"guided_district": 3.0, "guided_arterial": 1.0, "guided_link": 1.0, "lanes": 0.3, "speed": 0.2, "close_road": 0.2}
ROAD_MOVES = {"guided_arterial": 1.0, "guided_link": 1.0, "lanes": 0.3}   # second stage: roads only, on top of a homes-and-jobs plan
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
    verified: Score | None = None      # final plan re-scored at full accuracy, if a verify evaluator was given
    search_best: Score | None = None   # best score seen during the (loose accuracy) search, before pruning


@register("optimiser", "annealing")
class Annealing:
    def __init__(self, iterations: int = 300, t_start: float = 2.0, t_end: float = 0.02,
                 moves: dict[str, float] | None = None, seed: int = 1, prune: bool = True,
                 min_gain: float = 0.02,
                 workers: int = 1, checkpoint: str | None = None, checkpoint_every: int = 10,
                 resume: bool = False):
        self.iterations, self.t_start, self.t_end, self.seed = iterations, t_start, t_end, seed
        self.workers, self.checkpoint = max(1, workers), checkpoint
        self.checkpoint_every, self.resume = checkpoint_every, resume
        self.prune = prune
        self.min_gain = min_gain   # a change must make the score at least this much better to stay
        self.move_weights = moves or dict(DEFAULT_MOVES)
        self.moves = {n: get("move", n)() for n in self.move_weights}
        self.stop_requested = False

    def run(self, city: City, objective: Objective, ev: Evaluator, progress=None,
            verify_ev: Evaluator | None = None) -> OptimiseResult:
        """Optimises `city` in place and returns the log.

        With `workers` > 1, each round proposes that many changes from the current
        city and scores them at the same time in separate processes; the best of
        the ones the annealing rule accepts is kept. With a `checkpoint` path the
        search state is saved every `checkpoint_every` attempts, and `resume`
        carries on from it (the same starting city must be passed).

        Search with a loose `ev` for speed; pass a tight `verify_ev` and the final
        plan is re-scored against a baseline measured the same tight way.
        """
        rng = np.random.default_rng(self.seed)
        for m in self.moves.values():
            if hasattr(m, "bind"):
                m.bind(objective)               # guided moves rank candidates with the objective's weights
        names = list(self.moves)
        p = np.array([self.move_weights[n] for n in names], float)
        p /= p.sum()
        t0 = time.time()
        applied: list[Step] = []
        best_len = it = 0
        log: list[Step] = []
        trace: list = []
        done_s = 0.0
        ck = self._load_checkpoint() if self.resume else None
        if ck:
            objective.baseline = ck["baseline"]
            base, cur, best = ck["base"], ck["cur"], ck["best"]
            applied, best_len, it = ck["applied"], ck["best_len"], ck["it"]
            log, trace, done_s = ck["log"], ck["trace"], ck["seconds"]
            rng.bit_generator.state = ck["rng"]
            for s in applied:
                s.change.apply(city)
            print(f"  resumed from {self.checkpoint}: attempt {it}/{self.iterations}, "
                  f"{len(applied)} changes in play", flush=True)
        else:
            base = objective.set_baseline(city, ev)
            cur = best = base

        pool = _Pool(self.workers, city, objective, ev) if self.workers > 1 and it < self.iterations else None
        last_save = it
        try:
            while it < self.iterations and not self.stop_requested:
                batch = []                                  # (attempt number, temperature, change)
                for _ in range(min(self.workers, self.iterations - it)):
                    it += 1
                    T = self.t_start * (self.t_end / self.t_start) ** (it / self.iterations)
                    ch = self.moves[names[rng.choice(len(names), p=p)]].propose(city, rng)
                    if ch is None:
                        trace.append((it, cur.total, best.total))
                        if progress:
                            progress(it, self.iterations, cur.total, best.total)
                    else:
                        batch.append((it, T, ch))
                spent = sum(s.cost_nzd for s in applied)
                if pool:
                    outs = pool.try_all([(ch, spent) for _, _, ch in batch]) if batch else []
                else:
                    outs = [self._try(city, objective, ev, ch, spent) for _, _, ch in batch]
                chosen = None
                for (i, T, ch), (new, _) in zip(batch, outs):
                    delta = new.total - cur.total
                    if delta < 0 or rng.random() < math.exp(-delta / max(T, 1e-9)):
                        if chosen is None or new.total < chosen[2].total:
                            chosen = (i, ch, new)
                if chosen:
                    i, ch, new = chosen
                    ch.apply(city)
                    c = ch.cost_nzd(city)
                    step = Step(i, ch, ch.describe(city), cur.total, new.total, _diff(cur, new), c,
                                _reason(cur, new, c))
                    applied.append(step)
                    log.append(step)
                    cur = new
                    if pool:
                        pool.apply_all(ch)
                    if cur.total < best.total:
                        best, best_len = cur, len(applied)
                for i, _, _ in batch:
                    trace.append((i, cur.total, best.total))
                    if progress:
                        progress(i, self.iterations, cur.total, best.total)
                if self.checkpoint and it - last_save >= self.checkpoint_every:
                    self._save_checkpoint(objective, base, cur, best, applied, best_len, it, log, trace,
                                          done_s + time.time() - t0, rng)
                    last_save = it
        finally:
            if pool:
                pool.close()
        if self.checkpoint:
            self._save_checkpoint(objective, base, cur, best, applied, best_len, it, log, trace,
                                  done_s + time.time() - t0, rng)
        # roll back to the best city seen
        for s in reversed(applied[best_len:]):
            s.change.revert(city)
        kept = applied[:best_len]
        search_best = best
        if self.prune and verify_ev:
            # The search runs at a loose traffic accuracy, where differences between plans
            # are partly solver noise. Prune at full accuracy so only changes that really
            # help survive; this is what makes plans repeatable across seeds.
            tight = self._tight(city, objective, verify_ev, kept)
            kept = self._prune(city, tight, verify_ev, kept, progress)
            cost = sum(s.cost_nzd for s in kept)
            best = verified = tight.score(city, verify_ev, cost_nzd=cost)
        else:
            if self.prune:
                kept = self._prune(city, objective, ev, kept, progress)
            cost = sum(s.cost_nzd for s in kept)
            best = objective.score(city, ev, cost_nzd=cost)
            verified = None
        return OptimiseResult(base, best, kept, log, it, done_s + time.time() - t0, trace, verified, search_best)

    @staticmethod
    def _tight(city, objective, ev, kept):
        """A copy of `objective` whose baseline is measured at the accuracy of `ev`."""
        import copy
        for s in reversed(kept):
            s.change.revert(city)
        tight = copy.copy(objective)
        tight.baseline = {}
        tight.set_baseline(city, ev)
        for s in kept:
            s.change.apply(city)
        return tight

    @staticmethod
    def _try(city, objective, ev, ch, spent):
        """Score `ch` on top of the current city, then undo it."""
        ch.apply(city)
        c = ch.cost_nzd(city)
        try:
            return objective.score(city, ev, cost_nzd=spent + c), c
        finally:
            ch.revert(city)

    def _save_checkpoint(self, objective, base, cur, best, applied, best_len, it, log, trace, seconds, rng):
        state = dict(baseline=objective.baseline, base=base, cur=cur, best=best, applied=applied,
                     best_len=best_len, it=it, log=log, trace=trace, seconds=seconds,
                     rng=rng.bit_generator.state, seed=self.seed, iterations=self.iterations)
        tmp = f"{self.checkpoint}.tmp"
        with open(tmp, "wb") as f:
            pickle.dump(state, f)
        os.replace(tmp, self.checkpoint)

    def _load_checkpoint(self):
        if not self.checkpoint or not os.path.exists(self.checkpoint):
            return None
        with open(self.checkpoint, "rb") as f:
            ck = pickle.load(f)
        if ck["seed"] != self.seed or ck["iterations"] != self.iterations:
            raise ValueError(f"{self.checkpoint} was made with seed {ck['seed']} and {ck['iterations']} "
                             "attempts; use the same settings or delete it")
        return ck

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
        if self.workers > 1 and len(kept) > 1:
            return self._prune_parallel(city, objective, ev, kept, cur, touched)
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
            if without.total <= cur.total + self.min_gain:
                kept, cur = rest, without        # not worth it: leave it out
            else:
                s.change.apply(city)
                s.marginal = without.total - cur.total
                s.reason = (f"Without this change the score would be {s.marginal:.3f} worse. " + s.reason)
            k -= 1
        return kept


def _worker(conn, city, objective, ev, steps):
    """Child process: holds its own copy of the city and scores trial changes on request."""
    parallel.set_procs(1)   # these workers are the parallelism; no pools inside them
    try:
        while True:
            msg = conn.recv()
            if msg is None:
                return
            op, ch, spent = msg
            try:
                if op == "try":
                    out = Annealing._try(city, objective, ev, ch, spent)
                elif op == "apply":
                    out = ch.apply(city)
                elif op == "without":         # ch is an index into steps: score the plan without it
                    steps[ch].change.revert(city)
                    try:
                        out = objective.score(city, ev, cost_nzd=spent)
                    finally:
                        steps[ch].change.apply(city)
                else:                         # "drop"
                    out = steps[ch].change.revert(city)
                conn.send(("ok", out))
            except Exception:
                import traceback
                conn.send(("err", traceback.format_exc()))
    except EOFError:
        pass


class _Pool:
    """Worker processes (forked, so each starts with the current city) that score trials in parallel."""

    def __init__(self, n, city, objective, ev, steps=None):
        if "fork" not in mp.get_all_start_methods():
            raise RuntimeError("--workers needs Linux or macOS process forking. On Windows, run inside "
                               "WSL2 (Ubuntu), or use --workers 1.")
        parallel.shutdown()     # idle pool processes would be inherited by the workers
        ctx = mp.get_context("fork")
        self.conns, self.procs = [], []
        for _ in range(n):
            a, b = ctx.Pipe()
            pr = ctx.Process(target=_worker, args=(b, city, objective, ev, steps), daemon=True)
            pr.start()
            self.conns.append(a)
            self.procs.append(pr)

    def _get(self, conn):
        kind, val = conn.recv()
        if kind == "err":
            raise RuntimeError("worker failed:\n" + val)
        return val

    def try_all(self, jobs):
        for conn, (ch, spent) in zip(self.conns, jobs):
            conn.send(("try", ch, spent))
        return [self._get(conn) for conn, _ in zip(self.conns, jobs)]

    def apply_all(self, ch):
        for conn in self.conns:
            conn.send(("apply", ch, 0.0))
        for conn in self.conns:
            self._get(conn)

    def without_all(self, jobs):
        for conn, (i, cost) in zip(self.conns, jobs):
            conn.send(("without", i, cost))
        return [self._get(conn) for conn, _ in zip(self.conns, jobs)]

    def drop_all(self, i):
        for conn in self.conns:
            conn.send(("drop", i, 0.0))
        for conn in self.conns:
            self._get(conn)

    def close(self):
        for conn in self.conns:
            try:
                conn.send(None)
            except OSError:
                pass
        for pr in self.procs:
            pr.join(timeout=5)
            if pr.is_alive():
                pr.terminate()


def _prune_parallel_impl(self, city, objective, ev, kept, cur, touched):
    """Prune with several removal tests running at once.

    Tests are batched from the last change backwards; a batch only holds changes that
    touch different roads and zones. If any test says "better without it", the best of
    those is dropped and the rest of the batch is retested against the new plan.
    """
    steps = list(kept)
    alive = list(range(len(steps)))
    pending = list(reversed(alive))
    cost_of = lambda ids: sum(steps[i].cost_nzd for i in ids)
    pool = _Pool(self.workers, city, objective, ev, steps)
    try:
        while pending:
            now = [steps[i] for i in alive]
            batch: list[int] = []
            held: list[int] = []
            while pending and len(batch) < self.workers:
                i = pending.pop(0)
                s, pos = steps[i], alive.index(i)
                blockers = [x for x in now[pos + 1:] if not (s.change.commutes and x.change.commutes)]
                later = set().union(*[touched(x) for x in blockers]) if blockers else set()
                if touched(s) & later:
                    s.reason += " (Depends on a later change; not tested alone.)"
                    continue
                mine = touched(s)
                if any(mine & touched(steps[j]) and not (s.change.commutes and steps[j].change.commutes)
                       for j in batch):
                    held.append(i)               # shares a road/zone with a change already in the batch
                    break
                batch.append(i)
            pending = held + pending
            if not batch:
                continue
            total = cost_of(alive)
            outs = pool.without_all([(i, total - steps[i].cost_nzd) for i in batch])
            print(f"  prune: tested {len(batch)} changes, {len(pending)} left, {len(alive)} in plan", flush=True)
            drops = [(sc.total, i, sc) for i, sc in zip(batch, outs) if sc.total <= cur.total + self.min_gain]
            if drops:
                _, i, sc = min(drops, key=lambda d: d[0])
                steps[i].change.revert(city)
                pool.drop_all(i)
                alive.remove(i)
                cur = sc
                pending = [j for j in batch if j != i] + pending      # retest the rest vs the new plan
            else:
                for i, sc in zip(batch, outs):
                    steps[i].marginal = sc.total - cur.total
                    steps[i].reason = (f"Without this change the score would be {steps[i].marginal:.3f} worse. "
                                       + steps[i].reason)
    finally:
        pool.close()
    return [steps[i] for i in alive]


Annealing._prune_parallel = _prune_parallel_impl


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
