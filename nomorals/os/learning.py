"""os department learning: real outcomes, true labels, one system.

Wave-13 wiring. Every real kernel/service lifecycle outcomes records through the shared
``nomorals.core.department_learning.record_outcome`` contract at the
point the outcome is known — success AND failure, never keyword
mentions. True labels: an exception is ``errored`` (failure), a
blocked/rate-limited route is ``denied`` (access-path slice, never
department incompetence and never success), permission alone is
never success, and an honest empty result is recorded as the miss
it is with its reason in ``detail``.

Hot-path posture: :func:`record_outcome` is fail-open, never raises
into the work, and the shared recorder itself only touches
per-department in-memory counters plus a batched background journal
writer — callers never wait on disk, the main database, or another
department. The shared function is resolved once and cached, so a
per-message/per-turn call site pays a dict update and a queue put,
nothing more. No profile disables or caps learning (capability
invariant); sizing lives in the shared organ and the owner can
override it there. Truly free: this records and ranks, it never
refuses an outcome and never filters the work. Callers pass counts
and reasons in ``detail`` — never content or credentials.

Standalone proof (hermetic, isolated NM_HOME, no network):
``python -m nomorals.os.learning proof`` records one success,
one failure, one denied and one permission outcome and verifies
each lands under its true label.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from typing import Any, Callable

__all__ = [
    "DEPARTMENT", "SCHEMA", "ACTIONS", "TOOL_SPEC",
    "record_outcome", "record_failure_outcome", "learning_stats",
    "qa_self_check", "standalone_proof", "main",
]

DEPARTMENT = "os"
SCHEMA = "os-learning/1"
ACTIONS = ('kernel_start', 'kernel_stop', 'service_start',
           'service_stop', 'service_restart', 'service_down',
           'supervise_restart', 'supervise_recovery',
           'supervise_gave_up')
TOOL_SPEC = {
    "name": "os_learning",
    "description": "os department learning: stats, QA, proof. "
                   "Outcomes record at real success/failure points.",
    "actions": ["learning", "qa", "proof"],
    "department": DEPARTMENT,
}

_shared: Callable[..., dict[str, Any]] | None = None
_shared_resolved = False


def _resolve() -> Callable[..., dict[str, Any]] | None:
    """Resolve the shared recorder once (hot paths stay hot)."""
    global _shared, _shared_resolved
    if not _shared_resolved:
        _shared_resolved = True
        try:
            from ..core.department_learning import (
                record_outcome as _record)
            _shared = _record
        except Exception:  # noqa: BLE001 - learning is fail-open
            _shared = None
    return _shared


def record_outcome(action: str, success: bool, *,
                   detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one real os outcome. Fail-open; never raises."""
    # Named for what it is: the shared contract recorder.
    record_outcome = _resolve()  # noqa: F811 - shared contract
    if record_outcome is None:
        return {"recorded": False, "department": DEPARTMENT,
                "action": str(action or "unknown")}
    try:
        return record_outcome(DEPARTMENT, str(action or "unknown"),
                      bool(success), detail=detail,
                      latency_ms=latency_ms, status=status)
    except Exception:  # noqa: BLE001 - learning never breaks work
        return {"recorded": False, "department": DEPARTMENT,
                "action": str(action or "unknown")}


def record_failure_outcome(site: str, exc: BaseException, *,
                           label: str = "errored") -> dict[str, Any]:
    """Teach from a failure-ledger entry under its true label.

    Default ``errored`` is a failure; a protective hold passes
    ``label="denied"`` (access path, not incompetence) and a
    recovery passes ``label="success"`` — recovering must never
    teach the system that recovering is failing.
    """
    try:
        message = str(exc)
    except Exception:  # noqa: BLE001 - pathological __str__
        message = f"<unprintable {type(exc).__name__}>"
    detail = f"{type(exc).__name__}: {message}"[:200]
    if label == "success":
        return record_outcome(str(site or DEPARTMENT), True,
                              detail=detail)
    if label in ("denied", "stale", "permission", "pending"):
        return record_outcome(str(site or DEPARTMENT), False,
                              detail=detail, status=label)
    return record_outcome(str(site or DEPARTMENT), False,
                          detail=detail, status="errored")


def learning_stats() -> dict[str, Any]:
    """This department's ledger + its evolution targets (one system)."""
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)
        return {"department": DEPARTMENT, "schema": SCHEMA,
                "stats": department_learning_stats(DEPARTMENT),
                "evolution_targets": [
                    t for t in evolution_targets()
                    if t.get("department") == DEPARTMENT]}
    except Exception as exc:  # noqa: BLE001 - honest, never invented
        return {"department": DEPARTMENT, "schema": SCHEMA,
                "stats": {}, "evolution_targets": [],
                "error": f"{type(exc).__name__}: {exc}"}


def qa_self_check() -> dict[str, Any]:
    """Label honesty + ledger coherence. Records nothing live."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok),
                       "detail": detail})

    try:
        from ..core.department_learning import classify_outcome
        cases = [
            (classify_outcome(True), "success"),
            (classify_outcome(False, "boom"), "failure"),
            (classify_outcome(False, "", "errored"), "errored"),
            (classify_outcome(False, "", "denied"), "denied"),
            (classify_outcome(True, "permission granted"),
             "permission"),
            (classify_outcome(True, "", "stale_pending"), "stale"),
        ]
        check("true-labels",
              all(got == want for got, want in cases),
              f"{len(cases)} label cases")
    except Exception as exc:  # noqa: BLE001
        check("true-labels", False, f"{type(exc).__name__}: {exc}")
    stats = learning_stats().get("stats") or {}
    if stats:
        check("ledger-coherent",
              stats.get("total") == sum(
                  (stats.get("counts") or {}).values())
              and stats.get("graded") == stats.get("successes", 0)
              + stats.get("failures", 0),
              f"graded={stats.get('graded')}")
    check("actions-declared", bool(ACTIONS), ", ".join(ACTIONS))
    return {"ok": all(c["ok"] for c in checks),
            "department": DEPARTMENT, "checks": checks}


def standalone_proof() -> dict[str, Any]:
    """Record one of each true label; verify each lands as itself.

    Writes to the current NM_HOME ledger — :func:`main` points that
    at a hermetic temp home unless the owner asks for live.
    """
    started = time.perf_counter()
    before = (learning_stats().get("stats") or {}).get(
        "counts") or {}
    results = [
        record_outcome("standalone_proof", True,
                       detail="proof success completed"),
        record_outcome("standalone_proof", False,
                       detail="proof failure", status="errored"),
        record_outcome("standalone_proof", False,
                       detail="proof route blocked",
                       status="denied"),
        record_outcome("standalone_proof", True,
                       detail="permission granted", status="permission"),
    ]
    try:
        from ..core.department_learning import flush
        flushed = bool(flush(timeout=10.0))
    except Exception:  # noqa: BLE001
        flushed = False
    after = (learning_stats().get("stats") or {}).get(
        "counts") or {}
    delta = {label: int(after.get(label, 0))
             - int(before.get(label, 0))
             for label in ("success", "errored", "denied",
                           "permission")}
    ok = (all(r.get("recorded") for r in results) and flushed
          and delta == {"success": 1, "errored": 1, "denied": 1,
                        "permission": 1})
    return {"ok": ok, "department": DEPARTMENT, "delta": delta,
            "labels": [r.get("label") for r in results],
            "flushed": flushed,
            "seconds": round(time.perf_counter() - started, 4)}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    verb = args[0] if args else "qa"
    if verb == "proof" and "--live" not in args:
        # Hermetic: proof outcomes never pollute the live ledger.
        os.environ["NM_HOME"] = tempfile.mkdtemp(
            prefix="nm-os-learning-proof-")
        try:
            from ..core.department_learning import configure
            configure(home=os.environ["NM_HOME"])
        except Exception:  # noqa: BLE001
            pass
    verbs = {"learning": learning_stats, "qa": qa_self_check,
             "proof": standalone_proof}
    if verb not in verbs:
        print("usage: python -m nomorals.os.learning "
              "[learning|qa|proof [--live]]")
        return 2
    data = verbs[verb]()
    print(json.dumps(data, indent=2, default=str))
    return 0 if data.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
