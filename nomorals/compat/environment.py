"""Compat environment department: where am I, what is missing, so what.

The probe pipeline knows each feature in isolation; this specialist
composes the whole environment into one honest report: interpreter
and platform identity, the environment-variable surface (names and
set/unset only — values are the owner's, never echoed), a
remediation plan for every missing/too-old feature (install hint +
the pure-stdlib fallback that keeps the system whole meanwhile),
and a readiness verdict that distinguishes "everything present"
from "degraded but complete via fallbacks" from "a feature with no
fallback is missing".  Reports for many injected censuses render in
parallel lanes with per-report ordering and error isolation.

Truly free: the plan advises, never installs, gates, or refuses;
the owner may ignore every line of it.  Outcomes record into the
shared department-learning contract under true labels (missing
with fallback = denied access-path slice; missing without fallback
= failure), fail-open.

Standalone: ``python -m nomorals.compat.environment
[demo|doctor|health|report|plan]``.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from typing import Any, Iterable, Sequence

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = [
    "DEPARTMENT", "SCHEMA", "environment_report", "remediation_plan",
    "readiness", "report_many", "health", "metrics", "learning_stats",
    "qa_self_check", "self_proof", "main",
]

DEPARTMENT = "compat"
SCHEMA = "nomorals.compat.environment/v1"

#: Environment variables the system itself consults; presence is
#: reported, values never are.
_KNOWN_ENV = (
    "NM_HOME", "NM_PROFILE", "NM_COMPAT_WORKERS", "NM_COMPAT_SNAPSHOT",
    "NM_COMPAT_BINARY_TIMEOUT", "PATH", "HOME", "TERM", "LANG",
    "PYTHONPATH", "VIRTUAL_ENV",
)

_METRICS: dict[str, Any] = {
    "reports": 0, "plans": 0, "failures": 0, "last_report_at": None,
    "last_readiness": None,
}


def _record(action: str, success: bool, *, detail: str = "",
            status: str | None = None) -> None:
    """Record one environment outcome, true labels, fail-open."""
    try:
        from . import record_outcome

        record_outcome(action, success, detail=detail, status=status)
    except Exception:  # noqa: BLE001 — learning never breaks reports
        pass


def metrics() -> dict[str, Any]:
    """Environment counters: reports, plans, failures, readiness."""
    return {**_METRICS, "department": DEPARTMENT, "schema": SCHEMA}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats for compat (fail-open)."""
    try:
        from ..core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        return {"department": DEPARTMENT,
                "shared": department_learning_stats(DEPARTMENT),
                "evolution_targets": evolution_targets(5)}
    except Exception as exc:  # noqa: BLE001 — honest absence
        return {"department": DEPARTMENT, "known": False,
                "error": str(exc)}


def _interpreter() -> dict[str, Any]:
    """Interpreter/platform identity, no paths beyond the executable."""
    return {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "executable": sys.executable,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "system": platform.system(),
        "release": platform.release(),
        "in_venv": sys.prefix != getattr(sys, "base_prefix", sys.prefix),
    }


def _env_surface(extra: Iterable[str] = ()) -> dict[str, bool]:
    """Known env vars -> set/unset.  Values are never reported."""
    if isinstance(extra, (str, bytes, dict)) or any(
            not isinstance(n, str) or not n
            or not all(c.isalnum() or c == "_" for c in n)
            for n in extra):
        raise TypeError("extra_env must be a list of environment "
                        "names, not a bare string")
    names = list(_KNOWN_ENV) + [n for n in extra if n not in _KNOWN_ENV]
    return {name: bool(os.environ.get(name)) for name in names}


def _feature_rows(census: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Feature rows from an injected census or the live registry."""
    if census is not None:
        if not isinstance(census, dict):
            raise TypeError("census must be a dict")
        rows = census.get("features")
        if rows is None:
            rows = []
        if isinstance(rows, (str, bytes, dict)) \
                or not isinstance(rows, (list, tuple)):
            raise TypeError("census features must be a list of rows")
        checked = []
        for row in rows:
            if not isinstance(row, dict):
                raise TypeError("census feature rows must be dicts")
            if not isinstance(row.get("name"), str) \
                    or not row["name"].strip():
                raise ValueError("census feature row needs a name")
            for flag in ("present", "available"):
                if flag in row and not isinstance(row[flag], bool):
                    raise TypeError(
                        f"census {flag} must be a boolean")
            for field in ("version", "version_status", "min_version",
                          "install", "fallback"):
                if row.get(field) is not None and not isinstance(
                        row[field], str):
                    raise TypeError(
                        f"census {field} must be a string")
            checked.append(dict(row))
        return checked
    from . import detect_optional_dep, features

    return [detect_optional_dep(f.name) for f in features()]


def remediation_plan(census: dict[str, Any] | None = None,
                     ) -> dict[str, Any]:
    """Per-gap plan: install hint + fallback that keeps us whole.

    Every missing or too-old feature gets exactly one plan row;
    present-and-current features get none.  ``blocking`` marks a
    gap with no stdlib fallback — the only kind that can make the
    environment incomplete rather than merely degraded.
    """
    rows = _feature_rows(census)
    plan: list[dict[str, Any]] = []
    for row in rows:
        present = bool(row.get("present", row.get("available")))
        status = row.get("version_status") or (
            "ok" if present else "absent")
        if present and status == "ok":
            continue
        fallback = str(row.get("fallback") or "")
        plan.append({
            "name": row.get("name"), "status": status,
            "version": row.get("version"),
            "min_version": row.get("min_version"),
            "install": row.get("install") or "",
            "fallback": fallback, "blocking": not fallback,
        })
    plan.sort(key=lambda r: (not r["blocking"], str(r["name"])))
    _METRICS["plans"] += 1
    return {"schema": SCHEMA, "gaps": plan, "gap_count": len(plan),
            "blocking": sum(1 for r in plan if r["blocking"])}


def readiness(census: dict[str, Any] | None = None) -> dict[str, Any]:
    """Readiness verdict: complete / degraded-complete / incomplete."""
    plan = remediation_plan(census)
    if plan["gap_count"] == 0:
        verdict = "complete"
    elif plan["blocking"] == 0:
        verdict = "degraded-complete"
    else:
        verdict = "incomplete"
    return {"verdict": verdict, "gap_count": plan["gap_count"],
            "blocking": plan["blocking"],
            "ok": verdict != "incomplete"}


def environment_report(census: dict[str, Any] | None = None, *,
                       extra_env: Iterable[str] = (),
                       record: bool = True) -> dict[str, Any]:
    """The whole environment in one report, honestly labelled."""
    if not isinstance(record, bool):
        raise TypeError("record must be a boolean")
    started = time.perf_counter()
    try:
        plan = remediation_plan(census)
        verdict = ("complete" if plan["gap_count"] == 0 else
                   "degraded-complete" if plan["blocking"] == 0
                   else "incomplete")
        report = {
            "ok": verdict != "incomplete", "department": DEPARTMENT,
            "schema": SCHEMA, "interpreter": _interpreter(),
            "env": _env_surface(extra_env), "readiness": verdict,
            "plan": plan,
            "elapsed_ms": round(
                (time.perf_counter() - started) * 1000.0, 3),
        }
    except Exception as exc:
        _METRICS["failures"] += 1
        if record:
            _record("environment_report", False,
                    detail=f"errored: {type(exc).__name__}: {exc}",
                    status="errored")
        raise
    _METRICS["reports"] += 1
    _METRICS["last_report_at"] = time.time()
    _METRICS["last_readiness"] = verdict
    if record:
        # Missing-with-fallback is an access-path slice (denied),
        # missing-without-fallback is a failure; neither is success.
        _record("environment_report", verdict == "complete",
                detail=f"readiness={verdict} gaps={plan['gap_count']}",
                status=(None if verdict == "complete" else
                        "denied" if verdict == "degraded-complete"
                        else "failure"))
    return report


def report_many(censuses: Sequence[dict[str, Any] | None], *,
                workers: int | None = None,
                ) -> list[dict[str, Any]]:
    """Render many environment reports on parallel lanes, ordered.

    Width: explicit ``workers`` (owner override, ``0`` = sized to
    the work) else machine width capped by the batch; one bad
    census is isolated as an error row, never sinks the batch, and
    no report waits behind another's rendering.
    """
    if isinstance(censuses, (str, bytes, dict)):
        raise TypeError("censuses must be a sequence of censuses")
    if workers is not None and (isinstance(workers, bool)
                                or not isinstance(workers, int)):
        raise TypeError("workers must be an integer")
    items = list(censuses)
    if not items:
        return []
    width = len(items) if workers == 0 else max(
        1, min(workers or (os.cpu_count() or 1), len(items)))

    def _one(census: dict[str, Any] | None) -> dict[str, Any]:
        try:
            return environment_report(census, record=False)
        except Exception as exc:  # noqa: BLE001 — error isolation
            return {"ok": False,
                    "error": f"{type(exc).__name__}: {exc}"}

    if width == 1:
        return [_one(c) for c in items]
    with ThreadPoolExecutor(max_workers=width, work_kind="unknown") as pool:
        return list(pool.map(_one, items))


def health() -> dict[str, Any]:
    """Environment department health: readiness, metrics, learning."""
    try:
        verdict = readiness()
        ok = bool(verdict["ok"])
    except Exception as exc:  # noqa: BLE001 — health never raises
        verdict = {"verdict": "unknown", "error": str(exc)}
        ok = False
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": ok,
            "readiness": verdict, "metrics": metrics(),
            "learning": learning_stats().get("shared", {})}


def qa_self_check() -> dict[str, Any]:
    """QA gate: plan/readiness/report/parallel on injected censuses."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    complete = {"features": [{"name": "alpha", "available": True,
                              "version_status": "ok"}]}
    degraded = {"features": [
        {"name": "alpha", "available": True, "version_status": "ok"},
        {"name": "beta", "available": False, "version_status": "absent",
         "install": "pip install beta", "fallback": "stdlib beta"}]}
    incomplete = {"features": [
        {"name": "gamma", "available": False,
         "version_status": "absent", "install": "pip install gamma",
         "fallback": ""}]}
    check("readiness-complete",
          readiness(complete)["verdict"] == "complete")
    check("readiness-degraded",
          readiness(degraded)["verdict"] == "degraded-complete")
    check("readiness-incomplete",
          readiness(incomplete)["verdict"] == "incomplete")
    plan = remediation_plan(degraded)
    check("plan-names-gap-and-fallback",
          plan["gap_count"] == 1
          and plan["gaps"][0]["fallback"] == "stdlib beta"
          and not plan["gaps"][0]["blocking"])
    report = environment_report(degraded, record=False)
    check("report-env-names-only",
          all(isinstance(v, bool) for v in report["env"].values())
          and report["interpreter"]["python"])
    check("report-many-parallel",
          len(report_many([complete, degraded, incomplete],
                          workers=0)) == 3)
    ok = all(c["ok"] for c in checks)
    _record("environment_qa", ok,
            detail=f"{sum(c['ok'] for c in checks)}/{len(checks)} checks",
            status=None if ok else "failure")
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": ok,
            "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof: QA green + a live report, no network."""
    qa = qa_self_check()
    proof = {"ok": qa["ok"], "qa": qa,
             "report": environment_report(record=False)}
    _record("environment_self_proof", proof["ok"],
            status=None if proof["ok"] else "failure")
    return proof


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.compat.environment [action]``."""
    if isinstance(argv, (str, bytes)):
        print("compat environment: argv must be a list of arguments")
        return 2
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.compat.environment",
        description="Compat environment department standalone proof.")
    parser.add_argument(
        "action", nargs="?", default="demo",
        choices=["demo", "doctor", "health", "report", "plan"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(health(), indent=2, default=str))
        elif args.action == "report":
            print(json.dumps(environment_report(), indent=2,
                             default=str))
        elif args.action == "plan":
            print(json.dumps(remediation_plan(), indent=2, default=str))
        elif args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        else:
            proof = self_proof()
            print(json.dumps(proof, indent=2, default=str))
            return 0 if proof["ok"] else 1
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        _record("environment_main", False,
                detail=f"errored: {type(exc).__name__}: {exc}",
                status="errored")
        print(f"compat environment failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
