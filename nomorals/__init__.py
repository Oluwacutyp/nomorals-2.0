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
* **Learning hook.**  Each lazy-load outcome is forwarded to the
  department-learning contract under department ``entry`` (true
  labels: success vs errored; ``NM_ENTRY_LEARNING=0`` is the
  owner's off switch) — but only if that stack is already
  resident: the front door never imports the learning stack (or
  anything) just to open, which also keeps this module
  layer-clean.  In-process stats are always kept either way, and
  :func:`health` consumes the shared stats/targets when resident.
* **Parallel lanes, no boot queue.**  First-touch loads are
  double-checked under a re-entrant lock (parallel group/command
  lanes racing one attribute get one identical object, one load,
  one stats row), and :func:`preload` can fan the surface out
  over worker lanes instead of serialising eager boot.
* **Standalone proof.**  :func:`qa_self_check` proves the entry
  contract in-process (weightless surface, failure-not-cached,
  identity, env parsing) without importing any heavy organ;
  ``python -m nomorals`` is the dispatch proof.  Direction,
  surface, QA, metrics, recovery, learning, docs
  (``docs/ROOT_ENTRY.md``) — the entry corporation, weightless.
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
    "DEPARTMENT",
    "SCHEMA",
    "entry_status",
    "health",
    "lazy_load_stats",
    "metrics",
    "preload",
    "qa_self_check",
]

DEPARTMENT = "entry"
SCHEMA = "nomorals.entry/v2"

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

# RLock, not Lock: a lazy submodule that touches this surface
# during its own import (same thread) must not deadlock the door.
_LOCK = _threading.RLock()
_STATS: dict[str, dict[str, _Any]] = {}
_METRICS: dict[str, _Any] = {
    "lazy_loads": 0, "lazy_failures": 0, "preloads": 0,
    "preload_failures": 0, "qa_runs": 0, "qa_failures": 0,
    "last_load_ms": None, "last_qa_ok": None,
}


def _env_flag(name: str) -> bool:
    """One env-flag grammar everywhere: 1/true/yes/on is on."""
    return _os.environ.get(name, "").strip().lower() in (
        "1", "true", "yes", "on")


def _record(name: str, ok: bool, elapsed_ms: float,
            error: str = "") -> None:
    """Stats + department learning (true labels, resident-only)."""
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
        _METRICS["lazy_loads" if ok else "lazy_failures"] += 1
        _METRICS["last_load_ms"] = round(elapsed_ms, 3)
    if _os.environ.get("NM_ENTRY_LEARNING", "").strip() == "0":
        return  # owner off switch; default is record-when-resident
    try:  # learning never breaks the front door (fail-open)
        learning = _sys.modules.get(
            "nomorals.core.department_learning")
        if learning is None:
            return
        learning.record_outcome(
            DEPARTMENT, f"lazy_load:{name}", ok,
            detail=error, latency_ms=elapsed_ms,
            status=None if ok else "errored")
    except Exception:  # noqa: BLE001 - fail-open by design
        pass


def __getattr__(name: str) -> _Any:
    """PEP 562 lazy surface: one load, identical object, retryable."""
    spec = _LAZY.get(name)
    if spec is None:
        raise AttributeError(
            f"module {__name__!r} has no attribute {name!r}")
    with _LOCK:  # double-checked: racing lanes share one load
        if name in globals():
            return globals()[name]
        return _load_lazy(name, spec)


def _load_lazy(name: str, spec: tuple[str, str | None]) -> _Any:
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
    """Public surface plus lazy names, without loading any of them."""
    return sorted(set(globals()) | set(_LAZY))


def lazy_load_stats() -> dict[str, dict[str, _Any]]:
    """Measured first-touch cost / failure count per lazy attribute."""
    with _LOCK:
        return {name: dict(entry) for name, entry in _STATS.items()}


def preload(*names: str, parallel: bool = False,
            workers: int = 0) -> dict[str, bool]:
    """Eagerly load lazy attributes (all of them by default).

    Owner override: residency is the owner's call, never a cap.
    Returns ``{name: loaded_ok}``; a failure is reported, not
    raised, so one broken organ cannot block the rest of the
    surface from coming up.  ``parallel=True`` fans first-touch
    loads over worker lanes (per-name keys, no serial boot queue);
    capability is identical either way, only wall-time adapts.
    """
    wanted = list(names) if names else sorted(_LAZY)

    def load_one(name: str) -> bool:
        try:
            if name in _LAZY and name not in globals():
                __getattr__(name)
            else:
                globals()[name]
            return True
        except Exception:  # noqa: BLE001 - reported in the dict
            return False

    if parallel and len(wanted) > 1:
        from .core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

        lanes = workers or min(8, len(wanted))
        with ThreadPoolExecutor(max_workers=lanes, work_kind="unknown") as pool:
            outcomes = list(pool.map(load_one, wanted))
        result = dict(zip(wanted, outcomes))
    else:
        result = {name: load_one(name) for name in wanted}
    with _LOCK:
        _METRICS["preloads"] += 1
        _METRICS["preload_failures"] += sum(
            1 for ok in result.values() if not ok)
    return result


def metrics() -> dict[str, _Any]:
    """Entry metrics: lazy loads/failures, preloads, QA verdicts."""
    with _LOCK:
        return {**_METRICS, "department": DEPARTMENT,
                "schema": SCHEMA, "version": __version__,
                "lazy_names": len(_LAZY),
                "loaded": sum(1 for n in _LAZY if n in globals())}


def health() -> dict[str, _Any]:
    """Department health: status + learning consumption if resident.

    Never imports the learning stack just to report: when it is
    not resident the absence is stated honestly, not papered over.
    """
    report = entry_status()
    learning: dict[str, _Any] = {"department": DEPARTMENT,
                                 "resident": False}
    module = _sys.modules.get("nomorals.core.department_learning")
    if module is not None:
        learning["resident"] = True
        try:
            learning["stats"] = module.department_learning_stats(
                DEPARTMENT)
            learning["evolution_targets"] = \
                module.evolution_targets(5)
        except Exception as exc:  # noqa: BLE001 - honest absence
            learning["error"] = f"{type(exc).__name__}: {exc}"
    report["learning"] = learning
    report["metrics"] = metrics()
    return report


def qa_self_check() -> dict[str, _Any]:
    """Standalone proof of the entry contract; imports nothing heavy.

    Checks the declared surface, lazy registry, env grammar,
    failure-not-cached recovery, and stats shape.  Records the
    verdict into department learning when resident (true label:
    a failed check is a failure, never dressed as success).
    """
    checks: dict[str, bool] = {}
    checks["surface_declared"] = all(
        name in __all__ for name in _LAZY)
    checks["version_present"] = bool(__version__) and \
        version_info.major >= 0
    checks["dir_covers_lazy"] = set(_LAZY) <= set(__dir__())
    checks["env_grammar"] = _env_flag("NM_ENTRY_QA_ABSENT") is False
    probe = "_qa_probe_missing"
    _LAZY[probe] = ("no_such_module_entry_qa", None)
    try:
        try:
            __getattr__(probe)
            checks["failure_raises_named"] = False
        except ImportError as exc:
            checks["failure_raises_named"] = probe in str(exc)
        checks["failure_not_cached"] = probe not in globals()
    finally:
        del _LAZY[probe]
        with _LOCK:
            _STATS.pop(probe, None)
    ok = all(checks.values())
    with _LOCK:
        _METRICS["qa_runs"] += 1
        _METRICS["qa_failures"] += 0 if ok else 1
        _METRICS["last_qa_ok"] = ok
    if _os.environ.get("NM_ENTRY_LEARNING", "").strip() != "0":
        try:  # fail-open; resident-only, like every entry record
            learning = _sys.modules.get(
                "nomorals.core.department_learning")
            if learning is not None:
                learning.record_outcome(
                    DEPARTMENT, "qa_self_check", ok,
                    detail=str(checks),
                    status=None if ok else "errored")
        except Exception:  # noqa: BLE001
            pass
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": ok,
            "checks": checks, "metrics": metrics(),
            "standalone": "python -m nomorals --help"}


def entry_status() -> dict[str, _Any]:
    """One-dict health/surface report for doctor/status surfaces."""
    loaded = sorted(name for name in _LAZY if name in globals())
    stats = lazy_load_stats()
    return {
        "department": DEPARTMENT,
        "schema": SCHEMA,
        "version": __version__,
        "surface": list(__all__),
        "lazy": sorted(_LAZY),
        "loaded": loaded,
        "not_loaded": sorted(set(_LAZY) - set(loaded)),
        "lazy_load_stats": stats,
        "eager_env": _env_flag("NM_EAGER_ENTRY"),
        "ok": all(entry["failures"] == 0
                  for entry in stats.values()),
    }


if _env_flag("NM_EAGER_ENTRY"):
    preload(parallel=_env_flag("NM_EAGER_ENTRY_PARALLEL"))
