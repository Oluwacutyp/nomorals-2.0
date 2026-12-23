"""NoMorals Core (NMC) — the root entry corporation.

A self-hosted, self-improving multi-agent personal AI substrate.
The package is layered; see ARCHITECTURE.md. Layers may only import
downward::

    L1 core       -> kernel primitives
    L2 storage    -> persistence
    L3 cognition  -> memory, llm, training
    L4 capability -> tools, social
    L5 agents     -> orchestration
    L6 missions   -> autonomy
    L7 surface    -> cli, api

The invariant is machine-checked by ``tests/test_layering.py``.

Entry-corporation contract (wave 13)
------------------------------------
This module is the front door every process pays for, so it is a
complete but *weightless* corporation:

* **Fast boot, measured.**  Importing ``nomorals`` imports only
  :mod:`nomorals.version` (stdlib-only, no I/O).  The historical
  eager imports (organ bus, tier-0 rollback, family / location /
  offline) dragged ~160 modules into every bare ``import nomorals``
  — including ``python -m nomorals --help`` and every worker that
  only wanted a leaf submodule.  They are now PEP 562 lazy
  attributes: identical names, identical objects, paid for only by
  whoever actually touches them.  :func:`lazy_load_stats` reports
  the measured first-touch cost of each, so boot regressions are
  evidence, not vibes.
* **Clear surface.**  ``__all__`` is the whole public surface;
  :func:`entry_status` reports version, surface, what is loaded,
  and load timings/failures in one dict (doctor/status ready).
* **Error / recovery.**  A lazy load that fails raises
  ``ImportError`` chained to the real cause and is *not* cached —
  fix the cause and the next attribute access retries cleanly.
  Failures are counted in the stats (learning evidence), never
  silently swallowed into a half-initialised package.
* **Owner override, unlimited.**  ``NM_EAGER_ENTRY=1`` preloads the
  full surface at import (owner's explicit choice; e.g. a frozen
  binary that wants everything resident).  :func:`preload` does the
  same programmatically, optionally for named attributes only.
  Nothing here gates, caps, or filters anything.
* **Learning hook.**  With ``NM_ENTRY_LEARNING=1`` each lazy-load
  outcome is forwarded to the department-learning contract under
  department ``entry`` (true labels: success vs errored) — but
  only if that stack is already resident: the front door never
  imports the learning stack (or anything) just to open, which
  also keeps this module layer-clean.  In-process stats are
  always kept either way.
"""

from __future__ import annotations

import os as _os
import sys as _sys
import threading as _threading
import time as _time
from typing import Any as _Any

from .version import __version__, version_info

__all__ = [
    "__version__",
    "version_info",
    # Tier 0: persisted organ bus + promotion rollback registry.
    "PersistedBus",
    "record_promotion",
    "rollback",
    "rollback_all",
    "promotions",
    "promotion_status",
    # Family mode, location layer, offline mode.
    "family",
    "location",
    "offline",
    # Entry-corporation introspection / control.
    "entry_status",
    "lazy_load_stats",
    "preload",
]

#: Lazy attribute -> (submodule, attribute-in-submodule or None for
#: the submodule itself).  Single source of truth for the surface.
_LAZY: dict[str, tuple[str, str | None]] = {
    "PersistedBus": ("organs_bus", "PersistedBus"),
    "record_promotion": ("tier0_rollback", "record_promotion"),
    "rollback": ("tier0_rollback", "rollback"),
    "rollback_all": ("tier0_rollback", "rollback_all"),
    "promotions": ("tier0_rollback", "promotions"),
    "promotion_status": ("tier0_rollback", "promotion_status"),
    "family": ("family", None),
    "location": ("location", None),
    "offline": ("offline", None),
}

_LOCK = _threading.Lock()
_STATS: dict[str, dict[str, _Any]] = {}


def _record(name: str, ok: bool, elapsed_ms: float,
            error: str = "") -> None:
    with _LOCK:
        entry = _STATS.setdefault(
            name, {"loads": 0, "failures": 0, "last_ms": None,
                   "total_ms": 0.0, "last_error": ""})
        if ok:
            entry["loads"] += 1
        else:
            entry["failures"] += 1
            entry["last_error"] = error[:500]
        entry["last_ms"] = round(elapsed_ms, 3)
        entry["total_ms"] = round(entry["total_ms"] + elapsed_ms, 3)
    if _os.environ.get("NM_ENTRY_LEARNING", "").strip() in (
            "1", "true", "yes"):
        try:  # learning never breaks the front door
            learning = _sys.modules.get(
                "nomorals.core.department_learning")
            if learning is None:
                return
            learning.record_outcome(
                "entry", f"lazy_load:{name}", ok,
                detail=error, latency_ms=elapsed_ms,
                status=None if ok else "errored")
        except Exception:  # noqa: BLE001 - fail-open by design
            pass


def __getattr__(name: str) -> _Any:
    spec = _LAZY.get(name)
    if spec is None:
        raise AttributeError(
            f"module {__name__!r} has no attribute {name!r}")
    submodule, attr = spec
    started = _time.perf_counter()
    try:
        # Explicit branches, not import_module: static, layer-
        # checked imports that still cost nothing until touched.
        # (``from . import family`` here would recurse through
        # this very __getattr__, so submodule objects are taken
        # from sys.modules after a static submodule import.)
        if submodule == "organs_bus":
            from .organs_bus import PersistedBus

            obj = PersistedBus
        elif submodule == "tier0_rollback":
            from .tier0_rollback import (promotion_status,
                                         promotions,
                                         record_promotion,
                                         rollback, rollback_all)

            obj = {"promotion_status": promotion_status,
                   "promotions": promotions,
                   "record_promotion": record_promotion,
                   "rollback": rollback,
                   "rollback_all": rollback_all}[attr or name]
        elif submodule == "family":
            from .family import __all__ as _surface  # noqa: F401

            obj = _sys.modules[f"{__name__}.family"]
        elif submodule == "location":
            from .location import __all__ as _surface  # noqa: F401

            obj = _sys.modules[f"{__name__}.location"]
        elif submodule == "offline":
            from .offline import __all__ as _surface  # noqa: F401

            obj = _sys.modules[f"{__name__}.offline"]
        else:  # pragma: no cover - _LAZY is closed above
            raise AttributeError(f"unknown lazy submodule {submodule!r}")
    except Exception as exc:
        _record(name, False,
                (_time.perf_counter() - started) * 1000.0,
                f"{type(exc).__name__}: {exc}")
        # Not cached: the next access retries from a clean slate.
        raise ImportError(
            f"nomorals.{name}: lazy load of "
            f"nomorals.{submodule} failed: {exc}") from exc
    globals()[name] = obj  # cache: identical object thereafter
    _record(name, True, (_time.perf_counter() - started) * 1000.0)
    return obj


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_LAZY))


def lazy_load_stats() -> dict[str, dict[str, _Any]]:
    """Measured first-touch cost / failure count per lazy attribute."""
    with _LOCK:
        return {name: dict(entry) for name, entry in _STATS.items()}


def preload(*names: str) -> dict[str, bool]:
    """Eagerly load lazy attributes (all of them by default).

    Owner override: residency is the owner's call, never a cap.
    Returns ``{name: loaded_ok}``; a failure is reported, not
    raised, so one broken organ cannot block the rest of the
    surface from coming up.
    """
    wanted = list(names) if names else sorted(_LAZY)
    result: dict[str, bool] = {}
    for name in wanted:
        try:
            if name in _LAZY and name not in globals():
                __getattr__(name)
            else:
                globals()[name]
            result[name] = True
        except Exception:  # noqa: BLE001 - reported in the dict
            result[name] = False
    return result


def entry_status() -> dict[str, _Any]:
    """One-dict health/surface report for doctor/status surfaces."""
    loaded = sorted(name for name in _LAZY if name in globals())
    stats = lazy_load_stats()
    return {
        "department": "entry",
        "version": __version__,
        "surface": list(__all__),
        "lazy": sorted(_LAZY),
        "loaded": loaded,
        "not_loaded": sorted(set(_LAZY) - set(loaded)),
        "lazy_load_stats": stats,
        "eager_env": bool(_os.environ.get(
            "NM_EAGER_ENTRY", "").strip()),
        "ok": all(entry["failures"] == 0
                  for entry in stats.values()),
    }


if _os.environ.get("NM_EAGER_ENTRY", "").strip() in (
        "1", "true", "yes"):
    preload()
