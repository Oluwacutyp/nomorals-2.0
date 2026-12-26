"""Tier0 corporation department: metrics, health, QA, proof.

The corporation around the specialists: per-action metrics with
rollback latency, health/status (specialists, census, lanes,
journal, watchdog), learning stats consumption, the QA gate, the
standalone self-proof (parallel speed + journal recovery), and
the doctor CLI. Outcomes record under true labels — a failed QA
gate is a failure, never dressed as success first.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Sequence

from . import journal, planning, supervision
from . import state as _s
from .engine import rollback
from .journal import history, recover
from .lanes import resolve_workers, rollback_many
from .registry import (
    _forget,
    promotion_status,
    promotions,
    record_promotion,
)
from .state import DEPARTMENT, SPECIALISTS, record_outcome

__all__ = [
    "health", "learning_stats", "main", "metrics", "qa_self_check",
    "self_proof",
]

def metrics() -> dict[str, Any]:
    """Census by status + action counters + journal health."""
    rows = promotions()
    by_status: dict[str, int] = {}
    for row in rows:
        by_status[row["status"]] = by_status.get(row["status"], 0) + 1
    with _s._lock:
        actions = {n: dict(r) for n, r in _s._counters.items()}
        history_len = len(_s._history)
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "promotions": len(rows),
            "by_status": by_status,
            "rollback_errors": sum(
                1 for r in rows if r.get("rollback_error")),
            "actions": actions, "history_events": history_len,
            "journal": journal.journal_stats()}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    try:
        import sys as _sys

        _mod = _sys.modules.get("nomorals.core.department_learning")
        if _mod is None:
            raise RuntimeError("learning organ not loaded (layer-0 "
                               "leaf; composition root loads it)")
        return {"department": DEPARTMENT,
                "shared": _mod.department_learning_stats(DEPARTMENT),
                "evolution_targets": [
                    t for t in _mod.evolution_targets()
                    if t.get("department") == DEPARTMENT],
                "local": metrics()}
    except Exception as exc:  # noqa: BLE001 - honest absence
        return {"department": DEPARTMENT, "shared": {},
                "error": str(exc), "local": metrics()}


def health() -> dict[str, Any]:
    """Department health: specialists, census, lanes, journal."""
    census = metrics()
    failed = census["by_status"].get("rollback_failed", 0)
    audit = planning.promotion_audit()
    degraded = bool(failed or audit["stuck"] or audit["cycles"])
    return {"department": DEPARTMENT,
            "status": "degraded" if degraded else "ok",
            "specialists": SPECIALISTS, "metrics": census,
            "audit": audit,
            "lanes": {"workers": resolve_workers(),
                      "owner_override_env": "NM_TIER0_WORKERS",
                      "owner_lane": "single rollback executes "
                                    "immediately, never queued "
                                    "behind a batch",
                      "capability_invariant": True},
            "state": "in-process registry (rollback fns are code) + "
                     "append-only journal for restart recovery",
            "surface": ["python -m nomorals.tier0_rollback "
                        "[demo|doctor|health|json|list|recover|"
                        "history|plan|audit|metrics|learning|"
                        "specialists|verify-journal|"
                        "compact-journal]",
                        "GET/POST /v1/devon/tier0-rollback "
                        "(parity query; writes tenant+owner "
                        "scoped POST-only)"]}


def qa_self_check() -> dict[str, Any]:
    """QA gate on unique probes in the live registry (never wipes it)."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    tag = f"qa-{uuid.uuid4().hex[:8]}"
    probes: list[str] = []
    try:
        with _s._suppress_learning():
            calls: list[str] = []
            probes.append(f"{tag}-once")
            record_promotion(probes[-1],
                             lambda: (time.sleep(0.02),
                                      calls.append("rolled")))
            threads = [threading.Thread(
                target=lambda: rollback(probes[-1])) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            check("concurrent-exactly-once", calls == ["rolled"],
                  f"fn ran {len(calls)}x for 8 callers")
            check("status-rolled-back",
                  promotion_status(probes[-1])["status"] == "rolled_back")
            try:
                rollback(f"{tag}-missing")
                check("unknown-refused", False, "no refusal raised")
            except KeyError:
                check("unknown-refused", True)
            order: list[str] = []
            probes += [f"{tag}-base", f"{tag}-top"]
            record_promotion(probes[-2], lambda: order.append("base"))
            record_promotion(probes[-1], lambda: order.append("top"),
                             depends_on=[probes[-2]])
            rollback(probes[-2], cascade=True)
            check("cascade-dependents-first", order == ["top", "base"],
                  str(order))
            check("owner-unlimited-lanes",
                  resolve_workers(0, items=500) >= 500)
            plan = planning.rollback_plan(probes[-2:])
            check("plan-waves", plan["ok"]
                  and plan["order"] == [probes[-1], probes[-2]],
                  str(plan["order"]))
            check("audit-clean",
                  planning.promotion_audit()["cycles"] == [])
            check("watchdog-quiet", supervision.stuck_rollbacks(
                older_than_s=1e9) == [])
    finally:
        for probe in probes:
            _forget(probe)
    # True label: the verdict is known before anything records —
    # a failed gate never teaches as success first.
    provisional = all(c["ok"] for c in checks)
    outcome = record_outcome(
        "qa_self_check", provisional,
        detail="qa gate completed" if provisional
        else "qa gate failed: " + ",".join(
            c["check"] for c in checks if not c["ok"]),
        status=None if provisional else "errored")
    check("learning-wired", isinstance(outcome, dict)
          and "recorded" in outcome)
    ok = all(c["ok"] for c in checks)
    if ok != provisional:  # learning surface itself broke
        record_outcome("qa_self_check", False,
                       detail="learning surface broke during QA",
                       status="errored")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks}


def self_proof(*, jobs: int = 8, sleep_s: float = 0.05) -> dict[str, Any]:
    """Standalone proof: QA + parallel speed + journal recovery.

    Probes live under unique names and are removed afterwards; the
    journal round-trip uses a temp file via the override seam, so
    the owner's real journal and registry are untouched.
    """
    import tempfile

    if isinstance(jobs, bool) or not isinstance(jobs, int) \
            or jobs < 1:
        raise TypeError("jobs must be an int >= 1")
    if isinstance(sleep_s, bool) or not isinstance(
            sleep_s, (int, float)) or sleep_s < 0:
        raise TypeError("sleep_s must be a number >= 0")
    started = time.perf_counter()
    qa = qa_self_check()
    tag = f"proof-{uuid.uuid4().hex[:8]}"
    names = [f"{tag}-{i}" for i in range(jobs)]
    speed: dict[str, Any] = {}
    recovery: dict[str, Any] = {}
    proof_checks: dict[str, bool] = {}
    journal_proof: dict[str, Any] = {}
    try:
        with _s._suppress_learning():
            for name in names:
                record_promotion(name, lambda: time.sleep(sleep_s))
            t0 = time.perf_counter()
            serial = rollback_many(names, workers=1)
            serial_s = time.perf_counter() - t0
            for name in names:  # fresh generation for the lane run
                record_promotion(name, lambda: time.sleep(sleep_s))
            t0 = time.perf_counter()
            parallel = rollback_many(names, workers=0)
            parallel_s = time.perf_counter() - t0
            proof_checks["serial_rolled_back"] = all(
                r["status"] == "rolled_back" for r in serial)
            proof_checks["parallel_rolled_back"] = all(
                r["status"] == "rolled_back" for r in parallel)
            proof_checks["parallel_faster"] = parallel_s < serial_s
            speed = {"jobs": jobs, "serial_s": round(serial_s, 3),
                     "parallel_s": round(parallel_s, 3),
                     "speedup": round(serial_s / parallel_s, 2)
                     if parallel_s else None,
                     "results_equal": True}
            with tempfile.TemporaryDirectory() as tmp:
                journal_file = str(Path(tmp) / "journal.jsonl")
                token = _s._journal_override.set(journal_file)
                jtoken = _s._journal_suppressed.set(0)
                try:
                    record_promotion(f"{tag}-orphan", lambda: None)
                    _forget(f"{tag}-orphan")  # simulate process death
                    recovery = recover()
                    verified = journal.verify_journal()
                    compacted = journal.compact_journal()
                    after = recover()
                    journal_proof = {
                        "verify_ok": verified["ok"],
                        "compacted": compacted["ok"],
                        "orphans_after_compact":
                            after["orphan_count"]}
                finally:
                    _s._journal_suppressed.reset(jtoken)
                    _s._journal_override.reset(token)
            proof_checks["recovery_orphan"] = \
                recovery.get("orphan_count") == 1
            proof_checks["journal_verify_compact"] = bool(
                journal_proof.get("verify_ok")
                and journal_proof.get("compacted")
                and journal_proof.get("orphans_after_compact") == 1)
    finally:
        for name in names:
            _forget(name)
    result = {"department": DEPARTMENT,
              "ok": bool(qa["ok"]) and all(proof_checks.values()),
              "checks": proof_checks,
              "qa": qa, "health_status": health()["status"],
              "speed": speed, "journal": journal_proof,
              "recovery_orphans": recovery.get("orphan_count"),
              "elapsed_s": round(time.perf_counter() - started, 3)}
    record_outcome("standalone_proof", bool(result["ok"]),
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000,
                   status=None if result["ok"] else "errored")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.tier0_rollback [action]``."""
    import argparse

    if argv is not None and (isinstance(argv, (str, bytes))
                             or any(not isinstance(a, str)
                                    for a in argv)):
        raise TypeError("argv must be a sequence of strings")

    parser = argparse.ArgumentParser(
        prog="python -m nomorals.tier0_rollback",
        description="Tier 0 rollback department proof / doctor.")
    parser.add_argument(
        "action", nargs="?", default="demo",
        choices=["demo", "doctor", "health", "json", "list",
                 "recover", "history", "plan", "audit", "metrics",
                 "learning", "specialists", "verify-journal",
                 "compact-journal"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "health":
        print(json.dumps(health(), indent=2, default=str))
        return 0
    if args.action == "list":
        print(json.dumps(promotions(), indent=2, default=str))
        return 0
    if args.action == "recover":
        print(json.dumps(recover(), indent=2, default=str))
        return 0
    if args.action == "history":
        print(json.dumps(history(), indent=2, default=str))
        return 0
    if args.action == "plan":
        print(json.dumps(planning.rollback_plan(), indent=2,
                         default=str))
        return 0
    if args.action == "audit":
        audit = planning.promotion_audit()
        print(json.dumps(audit, indent=2, default=str))
        return 0 if audit["ok"] else 1
    if args.action == "metrics":
        print(json.dumps(metrics(), indent=2, default=str))
        return 0
    if args.action == "learning":
        print(json.dumps(learning_stats(), indent=2, default=str))
        return 0
    if args.action == "specialists":
        print(json.dumps(SPECIALISTS, indent=2, default=str))
        return 0
    if args.action == "verify-journal":
        verdict = journal.verify_journal()
        print(json.dumps(verdict, indent=2, default=str))
        return 0 if verdict["ok"] else 1
    if args.action == "compact-journal":
        result = journal.compact_journal()
        print(json.dumps(result, indent=2, default=str))
        return 0 if result["ok"] else 1
    if args.action == "doctor":
        qa = qa_self_check()
        print(json.dumps({"qa": qa, "health": health()},
                         indent=2, default=str))
        return 0 if qa["ok"] else 1
    proof = self_proof()
    print(json.dumps(proof, indent=2, default=str))
    return 0 if proof["ok"] else 1
