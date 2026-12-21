"""Use several CPU cores for the slow, independent parts of the model.

Two helpers, both built on forked worker processes (Linux/macOS/WSL; elsewhere everything
quietly runs on one core):

* `map_chunks(fn, tasks)`: a persistent pool for short jobs, such as shortest-path searches
  from different origins. Every task carries its own data.
* `fork_map(fn, items, ctx)`: a one-shot pool forked *after* `ctx` is set, so large objects
  such as a city are inherited rather than copied. Used for the hours of a simulated day.

Off by default (1 core), so code that already runs inside worker processes never nests pools.
Turn on with `set_procs(n)`, `--procs N` on the command line, or the REDRAWN_PROCS environment
variable (a number, or "auto" for every core).
"""
from __future__ import annotations

import multiprocessing as mp
import os
from concurrent.futures import ProcessPoolExecutor

_procs = 1
_pool: ProcessPoolExecutor | None = None
_pool_n = 0
_ctx = None          # inherited by fork_map workers


def cpu_count() -> int:
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:
        return os.cpu_count() or 1


def _parse(v) -> int:
    if v in (None, ""):
        return 1
    if str(v).lower() in ("auto", "all", "max"):
        return cpu_count()
    return max(1, min(int(v), cpu_count()))


def set_procs(n) -> int:
    """Set how many cores the model may use (None/1 = one, "auto" = all). Returns the value in force."""
    global _procs
    _procs = _parse(n)
    if _procs > 1 and "fork" not in mp.get_all_start_methods():
        print("note: more than one core needs process forking (Linux, macOS or WSL2); running on 1 core.", flush=True)
    if _procs == 1:
        shutdown()
    return get_procs()


def get_procs() -> int:
    """Cores in force; 1 where forking is unavailable or this process is itself a worker."""
    if _procs <= 1 or "fork" not in mp.get_all_start_methods() or mp.current_process().daemon:
        return 1
    return _procs


def shutdown():
    """Stop the persistent pool (call before forking other long-lived workers)."""
    global _pool, _pool_n
    if _pool is not None:
        _pool.shutdown(wait=True, cancel_futures=True)
    _pool, _pool_n = None, 0


def _serial_only():
    """Initializer for pool workers: never start a pool of their own."""
    global _procs, _pool
    _procs, _pool = 1, None


def _get_pool(n):
    global _pool, _pool_n
    if _pool is None or _pool_n != n:
        shutdown()
        _pool = ProcessPoolExecutor(n, mp_context=mp.get_context("fork"), initializer=_serial_only)
        _pool_n = n
    return _pool


def _call(args):
    fn, a = args
    return fn(*a)


def map_chunks(fn, tasks: list[tuple]) -> list:
    """Run fn(*task) for every task on the pool; results come back in task order."""
    n = min(get_procs(), len(tasks))
    if n <= 1:
        return [fn(*t) for t in tasks]
    return list(_get_pool(n).map(_call, [(fn, t) for t in tasks]))


def split(n_items: int, parts: int) -> list[slice]:
    """Contiguous, near-equal slices covering range(n_items)."""
    parts = max(1, min(parts, n_items))
    cuts = [round(i * n_items / parts) for i in range(parts + 1)]
    return [slice(cuts[i], cuts[i + 1]) for i in range(parts) if cuts[i + 1] > cuts[i]]


def _ctx_call(item):
    fn = _ctx[0]
    return fn(_ctx[1], item)


def fork_map(fn, items: list, ctx) -> list:
    """Run fn(ctx, item) for every item in forked workers that inherit ctx. Order is kept."""
    global _ctx
    n = min(get_procs(), len(items))
    if n <= 1:
        return [fn(ctx, it) for it in items]
    shutdown()                       # the persistent pool would also inherit ctx; keep one set of processes
    _ctx = (fn, ctx)
    try:
        with ProcessPoolExecutor(n, mp_context=mp.get_context("fork"), initializer=_serial_only) as ex:
            return list(ex.map(_ctx_call, items, chunksize=1))
    finally:
        _ctx = None
