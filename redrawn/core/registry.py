"""Plugin registry: the seam that makes every part swappable.

Kinds: importer, demand, simulator, metric, move, optimiser, change, layer.

    from redrawn.core.registry import register
    @register("metric", "noise_exposure")
    class NoiseExposure(Metric): ...

Any .py file in a plugins folder (default ./plugins) is imported at start-up, so
new modules work without editing the core code.
"""
from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path

_REGISTRY: dict[str, dict[str, type]] = {}


def register(kind: str, name: str):
    def deco(obj):
        _REGISTRY.setdefault(kind, {})[name] = obj
        obj.registry_name = name
        return obj
    return deco


def get(kind: str, name: str):
    load_builtins()
    try:
        return _REGISTRY[kind][name]
    except KeyError:
        avail = ", ".join(sorted(_REGISTRY.get(kind, {}))) or "none"
        raise KeyError(f"No {kind} called '{name}'. Available: {avail}") from None


def available(kind: str) -> dict[str, type]:
    load_builtins()
    return dict(_REGISTRY.get(kind, {}))


_loaded = False


def load_builtins():
    global _loaded
    if _loaded:
        return
    _loaded = True
    for mod in ("redrawn.core.changes", "redrawn.metrics.builtin", "redrawn.optimise.moves",
                "redrawn.optimise.annealing", "redrawn.demand.gravity", "redrawn.sim.assignment",
                "redrawn.data.synthetic", "redrawn.data.osm"):
        importlib.import_module(mod)


def load_plugins(folder: str | Path = "plugins") -> list[str]:
    load_builtins()
    loaded = []
    folder = Path(folder)
    if not folder.is_dir():
        return loaded
    for f in sorted(folder.glob("*.py")):
        if f.name.startswith("_"):
            continue
        spec = importlib.util.spec_from_file_location(f"redrawn_plugin_{f.stem}", f)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        loaded.append(f.stem)
    return loaded
