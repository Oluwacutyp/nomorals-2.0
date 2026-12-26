"""Museum failures corporation: metrics, health, QA, proof.

The corporation around the specialists: honest full-ledger
metrics census, health/status (writer lane, alerts, lanes,
learning), the non-destructive QA gate, the standalone proof
(real round-trip, net-zero ledger change, burst speed), and the
doctor CLI. Outcomes record under true labels — a failed QA
gate is a failure, never dressed as success first.
"""

from __future__ import annotations

import time
from typing import Any, Sequence

from . import analytics, interchange, writer
from . import state as _s
from .lanes import parallel_map, resolve_workers
from .ledger import (
    _aggregate,
    _aggregate_all,
    failure_count,
    format_failures,
    groups,
    query,
    recent_failures,
    record_failure,
)
from .model import Failure
from .state import DEPARTMENT, SPECIALISTS, record_outcome
from .writer import flush

__all__ = [
    "health", "learning_stats", "main", "metrics", "qa_self_check",
    "self_proof",
]

def metrics() -> dict[str, Any]:
    """Honest census over all kept entries + writer-lane health."""
    with _s._lock:
        _s._ensure_loaded()
        rows = list(_s._ledger)
        total = _s._total
        actions = {n: dict(r) for n, r in _s._counters.items()}
    aggregated = _aggregate_all(rows)
    now = time.time()
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    top = sorted(aggregated["groups"].values(),
                 key=lambda g: (-g["count"], -g["last_seen"]))[:10]
    return {"department": DEPARTMENT, "total": total,
            "kept": len(rows), "cap": _s._max_failures(),
            "by_site": dict(aggregated["by_site"]),
            "by_exc_type": dict(aggregated["by_type"]),
            "distinct_fingerprints": len(aggregated["groups"]),
            "top_groups": top,
            "oldest_ts": min((f.ts for f in rows), default=None),
            "newest_ts": max((f.ts for f in rows), default=None),
            "last_hour": sum(1 for f in rows if f.ts >= now - 3600),
            "last_day": sum(1 for f in rows if f.ts >= now - 86400),
            "actions": actions,
            "acknowledged": len(_s._acknowledged),
            "alert": analytics.alert_status(),
            "persistence": writer.writer_health()}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    try:
        from nomorals.core.department_learning import department_learning_stats, evolution_targets

        return {"department": DEPARTMENT,
                "shared": department_learning_stats(DEPARTMENT),
                "evolution_targets": [
                    t for t in evolution_targets()
                    if t.get("department") == DEPARTMENT],
                "local": metrics()}
    except Exception as exc:  # noqa: BLE001 - honest absence
        return {"department": DEPARTMENT, "shared": {},
                "error": str(exc), "local": metrics()}


def health() -> dict[str, Any]:
    """Department health: specialists, census, lanes, persistence."""
    census = metrics()
    persistence = census["persistence"]
    degraded = (not persistence["last_save_ok"]
                or (persistence["pending"] > 0
                    and not persistence["writer_alive"]
                    and persistence["mode"] == "writer-lane"))
    return {"department": DEPARTMENT,
            "status": "degraded" if degraded else "ok",
            "specialists": SPECIALISTS, "metrics": census,
            "lanes": {"workers": resolve_workers(),
                      "owner_override_env":
                          "NM_MUSEUM_FAILURES_WORKERS",
                      "writer_lane": "coalescing background "
                                     "persistence; recording never "
                                     "waits on disk",
                      "capability_invariant": True},
            "state": "durable failure ring via core.failure_store "
                     "+ writer lane (flush = durability barrier)",
            "surface": ["python -m nomorals.museum_failures "
                        "[demo|doctor|health|json|recent|groups|"
                        "metrics|trend|alerts|learning|"
                        "specialists]"]}


def qa_self_check() -> dict[str, Any]:
    """QA gate, non-destructive to the owner's ledger and count."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    before = failure_count()
    probe = Failure(ts=time.time(), site="qa", exc_type="Probe",
                    message="synthetic, never recorded")
    check("failure-shape", probe.site == "qa"
          and probe.fingerprint.startswith("qa:Probe:"))
    check("round-trip", Failure.from_dict(probe.to_dict()) == probe)
    check("malformed-row-skipped",
          Failure.from_dict({"ts": "x"}) is None)
    synthetic = [Failure(ts=1.0, site="a", exc_type="E", message="m"),
                 Failure(ts=2.0, site="a", exc_type="E", message="m"),
                 Failure(ts=3.0, site="b", exc_type="F", message="n")]
    aggregated = _aggregate(synthetic)
    check("grouping", aggregated["by_site"]["a"] == 2
          and len(aggregated["groups"]) == 2)
    check("format-answers", isinstance(format_failures(5), str))
    check("recent-bounded", len(recent_failures(3)) <= 3)
    check("lanes-ordered",
          parallel_map(lambda n: n * n, range(30), workers=6)
          == [n * n for n in range(30)])
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    check("query-limit-zero", query(limit=0) == [])
    check("trend-answers",
          analytics.trend(bucket_s=60, buckets=4)["buckets"] != [])
    check("retention-plan-dry",
          analytics.retention_plan(keep_last=0)["would_remove"]
          == len(recent_failures(None)))
    check("writer-health", "pending" in writer.writer_health())
    check("ledger-untouched", failure_count() == before)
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
    if ok != provisional:
        record_outcome("qa_self_check", False,
                       detail="learning surface broke during QA",
                       status="errored")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks}


def self_proof(*, burst: int = 300) -> dict[str, Any]:
    """Standalone proof: real round-trip, net-zero ledger change.

    Records probe failures (learning-suppressed), flushes to disk,
    queries/groups them back, measures burst recording speed on the
    writer lane, then removes exactly the probes and restores the
    ever-count — concurrent real failures are preserved, and the
    cleanup runs even when a proof check fails.
    """
    import uuid as _uuid

    if isinstance(burst, bool) or not isinstance(burst, int):
        raise TypeError("burst must be an int")
    if burst <= 0:
        raise ValueError("burst must be > 0")
    started = time.perf_counter()
    qa = qa_self_check()
    site = f"proof.{_uuid.uuid4().hex[:12]}"
    before_total = failure_count()
    checks: dict[str, bool] = {}
    record_s = 0.0
    try:
        with _s._suppress_learning():
            t0 = time.perf_counter()
            for i in range(burst):
                record_failure(site, ValueError(f"probe {i % 3}"))
            record_s = time.perf_counter() - t0
            checks["durable_flush"] = flush(timeout=10.0)
            found = query(site=site, limit=None)
            grouped = [g for g in groups(limit=None)
                       if g["site"] == site]
            checks["query_roundtrip"] = len(found) == burst
            checks["groups_roundtrip"] = (
                sum(g["count"] for g in grouped) == burst)
            checks["trend_answers"] = bool(
                analytics.trend(bucket_s=3600, buckets=2)["buckets"])
    finally:
        # Remove exactly the probes; restore the ever-count.
        with _s._suppress_learning():
            with _s._lock:
                kept = [f for f in _s._ledger if f.site != site]
                removed = len(_s._ledger) - len(kept)
                _s._ledger.clear()
                _s._ledger.extend(kept)
                _s._total -= removed
                _s._epoch += 1
                _s._generation += 1
                generation, total = _s._generation, _s._total
                rows = [{"ts": f.ts, "site": f.site,
                         "exc_type": f.exc_type,
                         "message": f.message} for f in kept]
            with _s._save_lock:
                _s._store.clear()
                _s._store.save(rows, total)
            with _s._writer_cond:
                _s._saved_generation = max(_s._saved_generation,
                                           generation)
                _s._writer_cond.notify_all()
    checks["net_zero_ledger"] = failure_count() == before_total
    result = {"department": DEPARTMENT,
              "ok": bool(qa["ok"]) and all(checks.values()),
              "checks": checks,
              "qa": qa, "health_status": health()["status"],
              "failures_total": failure_count(),
              "burst": {"records": burst,
                        "record_s": round(record_s, 3),
                        "records_per_s": round(burst / record_s)
                        if record_s else None,
                        "note": "writer lane: recording never waits "
                                "on disk; flush() is the barrier"},
              "elapsed_s": round(time.perf_counter() - started, 3)}
    record_outcome("standalone_proof", bool(result["ok"]),
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000,
                   status=None if result["ok"] else "errored")
    return result

def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.museum_failures [action]``."""
    import argparse
    import json

    parser = argparse.ArgumentParser(
        prog="python -m nomorals.museum_failures",
        description="Museum failure-ledger department proof / doctor.")
    parser.add_argument(
        "action", nargs="?", default="demo",
        choices=["demo", "doctor", "health", "json", "recent",
                 "groups", "metrics", "trend", "alerts",
                 "learning", "specialists"])
    if isinstance(argv, str):
        raise TypeError("argv must be a sequence of strings, "
                        "not a bare string")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "health":
        print(json.dumps(health(), indent=2, default=str))
        return 0
    if args.action == "recent":
        print(format_failures(20))
        return 0
    if args.action == "groups":
        print(json.dumps(groups(), indent=2, default=str))
        return 0
    if args.action == "metrics":
        print(json.dumps(metrics(), indent=2, default=str))
        return 0
    if args.action == "trend":
        print(json.dumps(analytics.trend(), indent=2, default=str))
        return 0
    if args.action == "alerts":
        print(json.dumps(analytics.alert_status(), indent=2,
                         default=str))
        return 0
    if args.action == "learning":
        print(json.dumps(learning_stats(), indent=2, default=str))
        return 0
    if args.action == "specialists":
        print(json.dumps(SPECIALISTS, indent=2, default=str))
        return 0
    if args.action == "doctor":
        qa = qa_self_check()
        print(json.dumps({"qa": qa, "health": health()},
                         indent=2, default=str))
        return 0 if qa["ok"] else 1
    proof = self_proof()
    print(json.dumps(proof, indent=2, default=str))
    return 0 if proof["ok"] else 1
