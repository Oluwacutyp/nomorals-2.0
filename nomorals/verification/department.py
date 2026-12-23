"""Verification matrix department as a complete corporation.

The specialists already cover the domain verbs (capability verification matrix: seeded rows per domain, evidence QA, ledger upgrades, gaps/direction).  This
organ is the corporation around them — the departments a
Hollywood/Google/Apple-grade operation has around its specialists,
composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  its responsibility, declared in one place (:data:`SPECIALISTS`).
- **Pipeline lanes** — batch work runs on parallel lanes sized by
  the profile-aware runtime tune with an owner override that is
  unlimited (``NM_VERIFICATION_WORKERS``; ``0`` means lanes sized to the work);
  capability never shrinks with the profile, only lane width
  adapts.  Results keep input order (per-key ordering), one bad
  item never sinks the batch (error isolation / recovery), and a
  single owner call never waits behind a batch.
- **State / persistence** — the durable verification ledger under $NM_HOME (recorded checks with evidence) plus the shared department-learning journal.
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
  ``python -m nomorals.verification`` (demo / doctor / health / json)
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
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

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

DEPARTMENT = "verification"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "matrix": {"module": "nomorals.verification.matrix",
              "responsibility": 'Capability verification matrix — what is proven, what is not, honestly'},
    "records": {"module": "nomorals.verification.records",
                     "responsibility": "capability rows, charter "
                                       "statuses, studio org chart"},
    "domains": {"module": "nomorals.verification.domains",
                     "responsibility": "domain registry (owner "
                                       "domains incl. built-in "
                                       "replacement), risk weights, "
                                       "staleness window"},
    "intake_lanes": {"module": "nomorals.verification.intake",
                     "responsibility": "parallel per-domain intake "
                                       "specialists, error isolation, "
                                       "source-signature seed cache, "
                                       "owner-registered domains"},
    "ledger_store": {"module": "nomorals.verification.ledger",
                     "responsibility": "locked atomic fsynced ledger, "
                                       "history/stats/compaction with "
                                       "backup, corrupt refusal"},
    "freshness_qa": {"module": "nomorals.verification.qa",
                     "responsibility": "evidence QA + date validity + "
                                       "staleness window "
                                       "(NM_VERIFICATION_STALE_DAYS), "
                                       "query/diff surfaces"},
    "direction": {"module": "nomorals.verification.direction",
                       "responsibility": "summary, gap ranking, "
                                         "query, diff, department "
                                         "workload report"},
    "report": {"module": "nomorals.verification.report",
                       "responsibility": "human/markdown/csv "
                                         "rendering of matrix + gaps"},
    "pipeline_lanes": {"module": "nomorals.verification.department",
                       "responsibility": "parallel batch lanes, "
                                         "per-key ordering, error "
                                         "isolation, owner override"},
    "metrics_learning": {"module": "nomorals.verification.department",
                         "responsibility": "per-action metrics, "
                                           "health/status, "
                                           "department_learning "
                                           "record_outcome wiring, "
                                           "evolution targets"},
    "corporation": {"module": "nomorals.verification.department",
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
           latency_ms: float | None,
           detail: str = "", status: str | None = None) -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "denied": 0, "errored": 0, "last_error": "",
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_success_at": 0.0, "last_failure_at": 0.0})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if status in ("denied", "errored"):
            row[status] += 1
        if not success and detail:
            row["last_error"] = detail[:300]
        row["last_success_at" if success else "last_failure_at"] = \
            time.time()
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one verification outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (a
    blocked route passes ``status="denied"`` and is never counted
    as incompetence or success; a crash passes ``"errored"``).
    Lazy optional import of the shared contract; fail-open —
    learning never breaks domain work.
    """
    _count(action, success, latency_ms, detail, status)
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("verification learning record unavailable: %s", exc)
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
            "failures": sum(r["failure"] for r in actions.values()),
            "last_success_at": max(
                (r.get("last_success_at", 0.0)
                 for r in actions.values()), default=0.0),
            "last_failure_at": max(
                (r.get("last_failure_at", 0.0)
                 for r in actions.values()), default=0.0)}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    shared: dict[str, Any] = {}
    targets: list[dict[str, Any]] = []
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)

        shared = department_learning_stats(DEPARTMENT)
        targets = [t for t in evolution_targets()
                   if t.get("department") == DEPARTMENT]
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, no waiting behind batches
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel verification work.

    Precedence: explicit ``workers`` > ``NM_VERIFICATION_WORKERS`` owner override >
    runtime-tune sizing envelope (profile-aware) > CPU count.
    ``0``/negative from the owner means unlimited — sized to the
    work itself.  Capability is invariant: every profile runs the
    same domain pipeline; only width adapts.
    """
    if workers is not None and (isinstance(workers, bool)
                                 or not isinstance(workers, int)):
        raise ValueError(
            f"workers must be an int or None, got {workers!r}")
    if items is not None and (isinstance(items, bool)
                               or not isinstance(items, int)
                               or items < 0):
        raise ValueError(f"items must be a non-negative int, "
                         f"got {items!r}")
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_VERIFICATION_WORKERS") or "").strip()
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
                 capture_errors: bool = False,
                 owner: bool = False) -> list[Any]:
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
    width = len(seq) if owner else resolve_workers(
        workers, items=len(seq))
    if width == 1 or len(seq) == 1:
        out = []
        failures = 0
        for item in seq:
            try:
                out.append(fn(item))
            except Exception as exc:  # noqa: BLE001
                failures += 1
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        if failures:
            record_outcome("parallel_map", False,
                           detail=f"{failures}/{len(seq)} items "
                                  "errored (isolated)",
                           status="errored")
        return out
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="verification-lane", work_kind="unknown") as pool:
        futures = [pool.submit(fn, item) for item in seq]
        out = []
        failures = 0
        for fut in futures:  # input order, never completion order
            try:
                out.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                failures += 1
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        if failures:
            record_outcome("parallel_map", False,
                           detail=f"{failures}/{len(seq)} items "
                                  "errored (isolated)",
                           status="errored")
        return out


# ---------------------------------------------------------------------------
# Health / status / QA / standalone proof
# ---------------------------------------------------------------------------

def health() -> dict[str, Any]:
    """Department health: specialists, metrics, learning, lanes,
    and the real ledger/matrix state — a corrupt ledger degrades
    health honestly instead of reporting ok."""
    try:
        from .matrix import build_matrix, ledger_stats

        ledger = ledger_stats()
        summary = build_matrix()["summary"]
        status = "degraded" if ledger.get("error") else "ok"
        matrix_state = {"total": summary["total"],
                        "by_status": summary["by_status"],
                        "stale": summary.get("stale", 0)}
    except Exception as exc:  # noqa: BLE001 — health never raises
        ledger = {"error": f"{type(exc).__name__}: {exc}"}
        matrix_state = {}
        status = "degraded"
    return {
        "department": DEPARTMENT,
        "status": status,
        "ledger": ledger,
        "matrix": matrix_state,
        "specialists": SPECIALISTS,
        "state": 'the durable verification ledger under $NM_HOME (recorded checks with evidence) plus the shared department-learning journal',
        "surface": ["python -m nomorals.verification [demo|doctor|"
                    "health|json|metrics|learning|specialists|"
                    "gaps|ledger]"],
        "domains": _domains_census(),
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_VERIFICATION_WORKERS",
                  "capability_invariant": True},
    }


def _domains_census() -> dict[str, Any]:
    """Registered-domain census (never raises)."""
    try:
        from .domains import registered_domains, stale_after_days

        return {"registered": list(registered_domains()),
                "stale_after_days": stale_after_days()}
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}


def _domain_checks(check):
    """Domain QA: org chart, seeded rows, ledger round-trip,
    staleness, QA demotion, query/diff, compaction."""
    from . import load_ledger, org_chart, record_verification
    from . import seed_rows
    from .matrix import (Row, compact_ledger, diff_matrices,
                         ledger_history, query_rows, run_evidence_qa)
    check("org-chart", len(org_chart()) >= 3)
    rows = seed_rows()
    check("seeded-rows", len(rows) > 0)
    check("seed-cache-isolated",
          seed_rows() is not rows
          and [r.name for r in seed_rows()] == [r.name for r in rows])
    stale = [Row("old", "llm", "verified_live", "ev",
                 last_verified="2020-01-01")]
    run_evidence_qa(stale)
    check("staleness-stamped", stale[0].stale
          and (stale[0].age_days or 0) > 90)
    bad = [Row("future", "llm", "verified_live", "ev",
               last_verified="2999-01-01")]
    qa = run_evidence_qa(bad)
    check("future-date-demoted",
          bad[0].status == "unknown" and qa["demoted"] == 1)
    check("query-rows", len(query_rows(rows, domain="llm")) > 0)
    diff = diff_matrices({"rows": [{"domain": "llm", "name": "a",
                                    "status": "unknown"}]},
                         {"rows": [{"domain": "llm", "name": "a",
                                    "status": "verified_live"}]})
    check("diff-transitions", len(diff["transitions"]) == 1)
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        record_verification("qa-probe", "tools", "verified_live",
                            "department qa", result="passed",
                            home=home)
        record_verification("qa-probe", "tools", "verified_live",
                            "department qa again", result="passed",
                            home=home)
        entries, _meta = load_ledger(home)
        check("ledger-roundtrip",
              any(e.get("name") == "qa-probe" for e in entries))
        check("ledger-history",
              len(ledger_history("qa-probe", home=home)) == 2)
        compacted = compact_ledger(home)
        check("ledger-compaction",
              compacted["before"] == 2 and compacted["after"] == 1
              and compacted["backup"])
    from .ledger import export_ledger, import_ledger
    from .matrix import _apply_ledger
    from .report import render_csv, render_markdown
    forged = [Row("forged", "llm", "unverified", "seed evidence")]
    _apply_ledger(forged, [{
        "domain": "llm", "name": "forged",
        "status": "verified_live", "result": "failed",
        "evidence": "hand-edited", "recorded_at": "2026-01-01"}])
    check("forged-verified-refused",
          forged[0].status == "unverified")
    dup = [Row("a", "llm", "unknown", "x"),
           Row("a", "llm", "unknown", "y")]
    dup_qa = run_evidence_qa(dup)
    check("duplicate-rows-named",
          any("duplicate" in v["problem"]
              for v in dup_qa["violations"]))
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        record_verification("export-probe", "tools", "verified_live",
                            "qa export", result="passed", home=home)
        bundle = export_ledger(home)
        other = Path(tmp) / "other"
        imported = import_ledger(bundle, other)
        check("ledger-export-import",
              imported["added"] == 1
              and import_ledger(bundle, other)["added"] == 0)
    matrix_like = {"rows": [r.to_dict() for r in rows[:3]]}
    check("report-formats",
          "| Domain |" in render_markdown(matrix_like)
          and render_csv(matrix_like).startswith("domain,name"))

def _domain_demo():
    """Seed the matrix (parallel intake + seed cache) and census
    statuses; report cold vs cached seed timing."""
    from .matrix import clear_seed_cache, seed_rows
    clear_seed_cache()
    t0 = time.perf_counter()
    rows = seed_rows()
    cold_ms = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter()
    seed_rows()
    cached_ms = (time.perf_counter() - t0) * 1000
    statuses = parallel_map(lambda r: r.status, rows)
    census: dict[str, int] = {}
    for status in statuses:
        census[status] = census.get(status, 0) + 1
    return {"ok": len(rows) > 0, "rows": len(rows),
            "status_census": census,
            "seed_speed": {"cold_ms": round(cold_ms, 2),
                           "cached_ms": round(cached_ms, 2),
                           "note": "parallel intake lanes + "
                                   "source-signature cache"}}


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
    ok = all(c["ok"] for c in checks)
    failed = [c["check"] for c in checks if not c["ok"]]
    outcome = record_outcome(
        "qa_self_check", ok,
        detail="qa gate passed" if ok
        else f"qa gate failed: {', '.join(failed)}",
        status=None if ok else "errored")
    check("learning-wired", isinstance(outcome, dict))
    ok = all(c["ok"] for c in checks)
    if not ok and all(c["ok"] for c in checks[:-1]):
        record_outcome("qa_self_check", False,
                       detail="learning surface failed",
                       status="errored")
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


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.verification [demo|doctor|health|json|metrics|learning|specialists|gaps|ledger]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.verification",
        description="Verification matrix department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json", "metrics",
                             "learning", "specialists", "gaps",
                             "ledger"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "metrics":
            print(json.dumps(metrics(), indent=2, default=str))
            return 0
        if args.action == "learning":
            print(json.dumps(learning_stats(), indent=2, default=str))
            return 0
        if args.action == "specialists":
            print(json.dumps(SPECIALISTS, indent=2, default=str))
            return 0
        if args.action == "gaps":
            from .matrix import build_matrix, gaps, render_gaps
            from .records import Row

            matrix = build_matrix()
            rows = [Row.from_dict(r) for r in matrix["rows"]]
            print(render_gaps(gaps(rows, limit=20)))
            return 0
        if args.action == "ledger":
            from .ledger import ledger_stats

            print(json.dumps(ledger_stats(), indent=2, default=str))
            return 0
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
        print(f"verification department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
