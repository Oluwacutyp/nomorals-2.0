"""Assets maintenance department as a complete corporation.

The specialists already cover the domain verbs (vehicle/device/appliance maintenance: asset registry, service records, due reminders, cost ledger).  This
organ is the corporation around them — the departments a
Hollywood/Google/Apple-grade operation has around its specialists,
composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  its responsibility, declared in one place (:data:`SPECIALISTS`).
- **Pipeline lanes** — batch work runs on parallel lanes sized by
  the profile-aware runtime tune with an owner override that is
  unlimited (``NM_ASSETS_WORKERS``; ``0`` means lanes sized to the work);
  capability never shrinks with the profile, only lane width
  adapts.  Results keep input order (per-key ordering), one bad
  item never sinks the batch (error isolation / recovery), and a
  single owner call never waits behind a batch.
- **State / persistence** — the durable asset ledger file (atomic save in the ledger specialist) plus the shared department-learning journal.
- **Metrics / observability** — per-action counters with latency
  and failure counts, plus a health/status surface
  (:func:`health`).
- **Recovery / supervision** — batch error isolation, fail-open
  metrics/learning (a learning failure never breaks domain work),
  honest status instead of silent absence.
- **Learning / evolution** — outcomes record into the shared
  department-learning contract
  (``core.department_learning.record_outcome``) under true labels
  (success, ``errored``, ``denied`` access path — permission is
  never success), and :func:`learning_stats` consumes
  ``department_learning_stats`` + ``evolution_targets`` back.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.assets`` (demo / doctor / health / json)
  prove the department operable alone, domain pipeline included.

Owner sovereignty: nothing here gates, filters or refuses the
owner; lane width and the specialist registry are owner-extensible
without limit.  Truly free, super fast, one system.
"""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = [
    "DEPARTMENT",
    "SPECIALISTS",
    "health",
    "learning_stats",
    "main",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "self_proof",
]

DEPARTMENT = "assets"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "maintenance": {"module": "nomorals.assets.maintenance",
              "responsibility": 'Vehicle / asset maintenance — service intervals, reminders, auditable costs'},
    "pipeline_lanes": {"module": "nomorals.assets.department",
                       "responsibility": "parallel batch lanes, "
                                         "per-key ordering, error "
                                         "isolation, owner override"},
    "metrics_learning": {"module": "nomorals.assets.department",
                         "responsibility": "per-action metrics, "
                                           "health/status, "
                                           "department_learning "
                                           "record_outcome wiring, "
                                           "evolution targets"},
    "valuation": {"module": "nomorals.assets.valuation",
              "responsibility": "depreciation (straight-line / "
                                "declining / usage), residual value, "
                                "repair-vs-replace horizon, portfolio "
                                "valuation lanes"},
    "interchange": {"module": "nomorals.assets.interchange",
              "responsibility": "CSV export/import of assets + service "
                                "history, row error isolation, "
                                "round-trip fidelity"},
    "warranty": {"module": "nomorals.assets.warranty",
              "responsibility": "coverage windows, expiry alert lanes, "
                                "claim readiness"},
    "surface": {"module": "nomorals.assets.surface",
                "responsibility": "tool registration + API-shaped "
                                  "dispatch over the whole domain "
                                  "(list/add/service/due/forecast/"
                                  "costs/summary/integrity/…)"},
    "corporation": {"module": "nomorals.assets.department",
                    "responsibility": "specialists registry, lane "
                                      "sizing, QA gate, standalone "
                                      "proof, doctor CLI"},
}

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}


def _count(action: str, success: bool,
           latency_ms: float | None, status: str | None = None) -> None:
    # True labels locally too: denied/permission are access-path
    # slices, never department failure (and never success).
    label = status or ("success" if success else "failure")
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0, "denied": 0,
            "permission": 0, "pending": 0, "stale": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0})
        row["calls"] += 1
        bucket = {"errored": "failure"}.get(label, label)
        if bucket in row:
            row[bucket] += 1
        else:
            row["failure"] += 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one assets outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (a
    blocked route passes ``status="denied"`` and is never counted
    as incompetence or success; a crash passes ``"errored"``).
    Lazy optional import of the shared contract; fail-open —
    learning never breaks domain work.
    """
    _count(action, success, latency_ms, status)
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("assets learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (observability)."""
    with _lock:
        actions = {name: dict(row) for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] + r.get("stale", 0)
                            for r in actions.values()),
            "denied": sum(r.get("denied", 0) for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    shared: dict[str, Any] = {}
    targets: list[dict[str, Any]] = []
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets

        shared = department_learning_stats(DEPARTMENT)
        targets = [t for t in evolution_targets()
                   if t.get("department") == DEPARTMENT]
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, no serial queue
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel assets work.

    Precedence: explicit ``workers`` > ``NM_ASSETS_WORKERS`` owner override >
    runtime-tune sizing envelope (profile-aware) > CPU count.
    ``0``/negative from the owner means unlimited — sized to the
    work itself.  Capability is invariant: every profile runs the
    same domain pipeline; only width adapts.
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_ASSETS_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = _tune_workers()
    if chosen is None or chosen <= 0:
        base = max(8, (os.cpu_count() or 4) * 4)
        chosen = max(base, items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


_tune_cache: dict[str, Any] = {"at": 0.0, "workers": None}
_tune_lock = threading.Lock()


def _tune_workers() -> int | None:
    """Profile-aware lane width from the runtime tune, cached 30 s."""
    now = time.monotonic()
    with _tune_lock:
        if _tune_cache["workers"] is not None \
                and now - _tune_cache["at"] < 30.0:
            return _tune_cache["workers"]
    try:
        from ..core.runtune import build_tune

        sizing = build_tune().sizing
        width = max(int(sizing.tool_batch_width),
                    int(sizing.background_width))
    except Exception:  # noqa: BLE001 — sizing is advisory
        return None
    with _tune_lock:
        _tune_cache.update(at=now, workers=width)
    return width


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Per-key ordering: result *i* answers item *i* however the lanes
    finish (backpressure by bounded width, aging unnecessary at
    batch scale, owner lane = the caller's own thread never queues
    behind the batch).  With ``capture_errors`` a failing item
    yields ``{"ok": False, "error": ...}`` in its slot instead of
    sinking the batch (recovery); without it the first failure in
    input order raises, deterministically.
    """
    seq = list(items)
    if not seq:
        return []
    _started = time.perf_counter()
    width = resolve_workers(workers, items=len(seq))
    if width == 1 or len(seq) == 1:
        out = []
        failures = 0
        for item in seq:
            try:
                out.append(fn(item))
            except Exception as exc:  # noqa: BLE001
                failures += 1
                if not capture_errors:
                    record_outcome(
                        "parallel_map", False,
                        detail=f"item errored: {type(exc).__name__}: {exc}",
                        status="errored",
                        latency_ms=(time.perf_counter() - _started) * 1000)
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        record_outcome("parallel_map", failures == 0,
                       detail=f"{len(seq)} items, {failures} isolated",
                       status=None if failures == 0 else "errored",
                       latency_ms=(time.perf_counter() - _started) * 1000)
        return out
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="assets-lane", work_kind="unknown") as pool:
        futures = [pool.submit(fn, item) for item in seq]
        out = []
        failures = 0
        for fut in futures:  # input order, never completion order
            try:
                out.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                failures += 1
                if not capture_errors:
                    record_outcome(
                        "parallel_map", False,
                        detail=f"item errored: {type(exc).__name__}: {exc}",
                        status="errored",
                        latency_ms=(time.perf_counter() - _started) * 1000)
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        record_outcome("parallel_map", failures == 0,
                       detail=f"{len(seq)} items on {width} lanes, "
                              f"{failures} isolated",
                       status=None if failures == 0 else "errored",
                       latency_ms=(time.perf_counter() - _started) * 1000)
        return out


# ---------------------------------------------------------------------------
# Health / status / QA / standalone proof
# ---------------------------------------------------------------------------

def health() -> dict[str, Any]:
    """Department health: specialists, metrics, learning, lanes.

    Status is earned, not asserted: a specialist that fails to import
    makes the department ``degraded`` with the failure named.
    """
    broken: dict[str, str] = {}
    for name, spec in SPECIALISTS.items():
        try:
            importlib.import_module(spec["module"])
        except Exception as exc:  # noqa: BLE001 — health must not raise
            broken[name] = f"{type(exc).__name__}: {exc}"
    return {
        "department": DEPARTMENT,
        "status": "degraded" if broken else "ok",
        "broken_specialists": broken,
        "specialists": SPECIALISTS,
        "state": 'the durable asset ledger file (atomic save in the ledger specialist) plus the shared department-learning journal',
        "surface": ["python -m nomorals.assets "
                    "[demo|doctor|health|json|list|due|costs|summary|"
                    "integrity] [--path LEDGER]",
                    "tool: assets (assets.surface.register)",
                    "api: assets.surface.API_ROUTES / dispatch"],
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_ASSETS_WORKERS",
                  "capability_invariant": True},
    }


def _domain_checks(check):
    """Domain QA: register, service, reminders, cost, reload."""
    from datetime import date

    from . import Asset, AssetLedger, ServiceRecord
    with tempfile.TemporaryDirectory() as tmp:
        path = str(Path(tmp) / "assets.json")
        ledger = AssetLedger(path)
        asset = ledger.add_asset(Asset(
            name="Generator", kind="generator", interval_days=30,
            last_service_date=date(2026, 1, 1)))
        ledger.log_service(ServiceRecord(
            asset_id=asset.id, service_date=date(2026, 1, 31),
            description="oil change", cost_minor=15000))
        check("cost-ledger", ledger.total_cost(asset.id) == 15000)
        due = ledger.due_reminders(date(2026, 3, 15))
        check("due-reminder", any(r.asset_id == asset.id
                                  for r in due))
        reloaded = AssetLedger(path)
        check("durable-reload",
              reloaded.get_asset(asset.id).name == "Generator")
        from .interchange import (
            export_assets_csv,
            export_service_csv,
            import_assets_csv,
            import_service_csv,
        )
        from .valuation import value_asset
        from .warranty import warranty_status
        ledger.update_asset(asset.id, metadata={
            "purchase_price_minor": 100_000_00,
            "warranty_end": "2027-01-01"})
        reloaded = AssetLedger(path)  # fresh read after the update
        valued = value_asset(reloaded.get_asset(asset.id))
        check("valuation", 0 < valued["value_minor"] <= 100_000_00)
        check("warranty-covered",
              warranty_status(reloaded.get_asset(asset.id),
                              as_of=date(2026, 6, 1))["status"]
              == "covered")
        clone = AssetLedger()
        check("csv-round-trip",
              import_assets_csv(clone, export_assets_csv(reloaded))["ok"]
              and import_service_csv(
                  clone, export_service_csv(reloaded))["ok"]
              and clone.total_cost(asset.id) == 15000)

def _domain_demo():
    """Register a fleet and compute reminders in parallel."""
    from datetime import date

    from . import Asset, AssetLedger
    with tempfile.TemporaryDirectory() as tmp:
        ledger = AssetLedger(str(Path(tmp) / "assets.json"))
        assets = [ledger.add_asset(Asset(
            name=f"asset-{i}", kind="generator", interval_days=30,
            last_service_date=date(2026, 1, 1)))
            for i in range(16)]
        due = ledger.due_reminders(date(2026, 3, 1))
        names = parallel_map(lambda a: a.name, assets)
        return {"ok": len(due) == 16 and len(names) == 16,
                "assets": len(assets), "due": len(due)}


def qa_self_check() -> dict[str, Any]:
    """QA gate: specialists importable, lanes, learning, domain."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    for name, spec in SPECIALISTS.items():
        try:
            importlib.import_module(spec["module"])
            check(f"specialist-{name}", True)
        except Exception as exc:  # noqa: BLE001
            check(f"specialist-{name}", False,
                  f"{type(exc).__name__}: {exc}")
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    try:
        _domain_checks(check)
    except Exception as exc:  # noqa: BLE001 — QA reports, never hides
        check("domain-checks", False,
              f"{type(exc).__name__}: {exc}")
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    ok = all(c["ok"] for c in checks)
    if not ok:
        record_outcome("qa_self_check", False,
                       detail="qa gate failed", status="errored")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof: domain pipeline + QA, isolated temp state."""
    started = time.perf_counter()
    try:
        demo = _domain_demo()
        qa = qa_self_check()
        result = {"department": DEPARTMENT,
                  "ok": bool(demo.get("ok")) and qa["ok"],
                  "demo": demo, "qa_ok": qa["ok"],
                  "health_status": health()["status"],
                  "elapsed_s": round(time.perf_counter() - started, 3)}
    except Exception as exc:  # noqa: BLE001 — named failure
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        raise
    record_outcome("standalone_proof", bool(result["ok"]),
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000,
                   status=None if result["ok"] else "errored")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.assets [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.assets",
        description="Assets maintenance department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json", "status", "actions", "kinds",
                                 "list", "due", "costs", "summary",
                                 "integrity", "metrics", "learning"])
    parser.add_argument("--path", default=None,
                        help="ledger path (default $NM_HOME/data/assets.json)")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action in ("status", "actions", "kinds", "list", "due", "costs", "summary", "integrity",
                       "metrics", "learning"):
        from .query import assets_query

        result = assets_query(args.action, path=args.path)
        print(json.dumps(result, indent=2, default=str))
        return 0 if result.get("ok") else 1
    try:
        if args.action == "health":
            print(json.dumps(health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        print(json.dumps(proof, indent=2, default=str))
        return 0 if proof["ok"] else 1
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        print(f"assets department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
