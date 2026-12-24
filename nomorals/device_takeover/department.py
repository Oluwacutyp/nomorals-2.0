"""The device-takeover department as a corporation: specialist
registry, capability matrix, profile-aware sizing, parallel
lanes with owner reserve, metrics + learning, QA self-check,
standalone self-proof, chat/tool surface.

Standalone: ``python -m nomorals.device_takeover`` runs the
self-proof (fake hosts only — no real device is touched).
"""
from __future__ import annotations

import argparse
import json
import threading
import time
from collections import Counter
from ..core.farm_executor import FarmThreadPoolExecutor
from typing import Any, Callable, Optional, Sequence

from .devices import (CAPABILITIES, DeviceKind, OSKind,
                      capability_plan, sizing_for)

__all__ = [
    "specialist_registry", "capability_matrix", "sizing",
    "metrics", "record_outcome", "learning_stats",
    "evolution_targets", "parallel_map", "qa_self_check",
    "self_proof", "department_status", "health", "doctor",
    "handle", "run_device_takeover_department", "main",
]

_SPECIALISTS: dict[str, dict[str, str]] = {
    "devices": {"does": "enrollment, kinds, transports, "
                "capability invariant, profile sizing",
                "module": "devices"},
    "sovereignty": {"does": "owner grants, instant stop, "
                    "take-back, hash-chained audit",
                    "module": "sovereignty"},
    "vision": {"does": "semantic/OCR/detector perception, "
               "grounding, diffing, coordinate mapping",
               "module": "vision"},
    "inputs": {"does": "mouse/keyboard/touch/gamepad synthesis "
               "and cross-device translation", "module": "inputs"},
    "apps": {"does": "IPC→semantic (UIA/AX/AT-SPI/UIAutomator)→"
             "keyboard→pixel app automation ladder",
             "module": "apps"},
    "host": {"does": "native-citizen embodiment: processes, "
             "files, network, peripherals, drivers, packages, "
             "services, sessions, hardware, IPC, presence",
             "module": "host"},
    "provision": {"does": "self-provision tools/drivers/runtimes "
                  "beyond catalogue, probe-verified",
                  "module": "provision"},
    "deployment": {"does": "deploy residence through a host, "
                   "fan-out, many hands, perfect recall",
                   "module": "deployment"},
    "loop": {"does": "perceive→decide→act→verify task loop, "
             "recovery, stuck detection, parallel lanes",
             "module": "loop"},
    "games": {"does": "play games on the system: perception-"
              "action loop, intent mapping, skill memory",
              "module": "games"},
    "drivers": {"does": "driver protocol, fake hosts, unbound-"
                "leg refusal by name", "module": "drivers"},
    "benchmark": {"does": "computer-use field catalogue, "
                  "surpass matrix, runnable task suite",
                  "module": "benchmark"},
}

_lock = threading.Lock()
_outcomes: Counter = Counter()
_latencies: list[float] = []


def specialist_registry() -> dict[str, Any]:
    return {"specialists": {k: dict(v) for k, v in
                            sorted(_SPECIALISTS.items())},
            "count": len(_SPECIALISTS)}


def capability_matrix() -> dict[str, Any]:
    """Every kind × every capability, with its route. Invariant:
    no cell is ever missing."""
    from .devices import Device
    matrix: dict[str, Any] = {}
    for kind in DeviceKind:
        device = Device(id=f"matrix-{kind.value}", name=kind.value,
                        kind=kind, os=OSKind.LINUX, owner_id="owner")
        plan = capability_plan(device)
        matrix[kind.value] = {
            "native": sorted(c for c, r in plan.items()
                             if r["route"] == "native"),
            "synthesised": {c: r["via"] for c, r in plan.items()
                            if r["route"] == "synthesised"},
            "total": len(plan),
        }
    return {"capabilities": sorted(CAPABILITIES),
            "capability_count": len(CAPABILITIES),
            "kinds": matrix,
            "invariant": all(v["total"] == len(CAPABILITIES)
                             for v in matrix.values())}


def sizing(profile: str = "") -> dict[str, Any]:
    """Profile-aware widths per kind. Composes the environment
    profile detector when available; capability never narrows."""
    detected = profile
    if not detected:
        try:
            from nomorals.core.profile import detect_profile
            detected = detect_profile().name  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - sizing must not die here
            detected = "pc"
    return {"profile": detected,
            "kinds": {kind.value: sizing_for(kind, detected).to_dict()
                      for kind in DeviceKind}}


def record_outcome(kind: str, surface: str, success: bool, *,
                   latency_ms: float = 0.0) -> None:
    with _lock:
        _outcomes[(kind, surface, bool(success))] += 1
        if latency_ms:
            _latencies.append(latency_ms)


def metrics() -> dict[str, Any]:
    with _lock:
        total = sum(_outcomes.values())
        ok = sum(n for (_, _, s), n in _outcomes.items() if s)
        lat = list(_latencies)
    return {"outcomes": total, "succeeded": ok,
            "success_rate": round(ok / total, 3) if total else None,
            "avg_latency_ms": round(sum(lat) / len(lat), 3)
            if lat else None}


def learning_stats() -> dict[str, Any]:
    with _lock:
        rows = {}
        for (kind, surface, success), n in _outcomes.items():
            row = rows.setdefault(f"{kind}/{surface}",
                                  {"ok": 0, "fail": 0})
            row["ok" if success else "fail"] += n
    for row in rows.values():
        total = row["ok"] + row["fail"]
        row["rate"] = round(row["ok"] / total, 3) if total else None
    return {"surfaces": rows}


def evolution_targets(limit: int = 10) -> list[dict[str, Any]]:
    """Weakest surfaces first — where the department grows next."""
    stats = learning_stats()["surfaces"]
    ranked = sorted(stats.items(),
                    key=lambda kv: (kv[1]["rate"] is None,
                                    kv[1]["rate"] or 0))
    targets = [{"surface": k, **v,
                "action": "hunt root cause, add route/leg, "
                          "re-benchmark"}
               for k, v in ranked[:limit] if (v["rate"] or 1) < 1]
    if not targets:
        targets = [{"surface": "live_proof",
                    "action": "bind real legs per host kind and "
                              "prove live with Stephanie"}]
    return targets


def parallel_map(items: Sequence[Any], fn: Callable[[Any], Any], *,
                 profile: str = "pc",
                 kind: DeviceKind = DeviceKind.LAPTOP) -> list[Any]:
    """Profile-sized parallel map; order preserved."""
    if not items:
        return []
    lanes = max(2, min(sizing_for(kind, profile).lanes, len(items)))
    # Generic door: caller-supplied fn, physics unknowable here.
    with FarmThreadPoolExecutor(max_workers=lanes,
                                department="device_takeover",
                                work_kind="unknown") as pool:
        return list(pool.map(fn, items))


def qa_self_check() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name: str, fn: Callable[[], Any]) -> None:
        try:
            detail = fn()
            checks.append({"check": name, "ok": True,
                           "detail": str(detail)[:200]})
        except Exception as exc:  # noqa: BLE001
            checks.append({"check": name, "ok": False,
                           "detail": f"{type(exc).__name__}: {exc}"})

    def invariant() -> str:
        m = capability_matrix()
        assert m["invariant"]
        return f"{m['capability_count']} caps × {len(m['kinds'])} kinds"

    def stop() -> str:
        from .sovereignty import OwnerGate, Scope
        gate = OwnerGate()
        gate.grant("d", owner_id="o", actor="o",
                   scopes=[Scope.CONTROL])
        gate.stop_all(actor="o")
        try:
            gate.check("d", Scope.CONTROL)
        except Exception:
            return "stop latches"
        raise AssertionError("check passed after stop")

    def no_self_grant() -> str:
        from .errors import SovereigntyError
        from .sovereignty import OwnerGate, Scope
        gate = OwnerGate()
        try:
            gate.grant("d", owner_id="o", actor="devon",
                       scopes=[Scope.CONTROL])
        except SovereigntyError:
            return "self-grant refused"
        raise AssertionError("self-grant allowed")

    def benchmark() -> str:
        from .benchmark import run_benchmark
        out = run_benchmark()
        assert out["passed"] == out["total"], out["tasks"]
        return f"{out['passed']}/{out['total']} tasks"

    def stephanie_example() -> str:
        from .deployment import stephanie_system_example
        out = stephanie_system_example()
        assert out["deploy_ok"] and out["game_score"] > 0
        return f"deployed, browsed, edited, game {out['game_score']}"

    for name, fn in [("capability_invariant", invariant),
                     ("owner_stop", stop),
                     ("no_self_grant", no_self_grant),
                     ("benchmark_suite", benchmark),
                     ("stephanie_system_example", stephanie_example)]:
        check(name, fn)
    return {"ok": all(c["ok"] for c in checks), "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof over fake hosts: QA + benchmark + example
    + speed of parallel lanes. Honest about live proof owed."""
    t0 = time.perf_counter()
    qa = qa_self_check()
    from .benchmark import run_benchmark, surpass_matrix
    bench = run_benchmark()

    def nap(i: int) -> int:
        time.sleep(0.02)
        return i * i

    t1 = time.perf_counter()
    parallel_map(list(range(24)), nap, profile="workstation",
                 kind=DeviceKind.WORKSTATION)
    parallel_ms = (time.perf_counter() - t1) * 1000
    return {
        "department": "device_takeover",
        "qa": qa,
        "benchmark": {"passed": bench["passed"],
                      "total": bench["total"],
                      "score": bench["score"]},
        "surpass_dimensions": len(surpass_matrix()["dimensions"]),
        "parallel_24_jobs_ms": round(parallel_ms, 1),
        "serial_estimate_ms": 24 * 20,
        "wall_ms": round((time.perf_counter() - t0) * 1000, 1),
        "live_proof": "owed — fake drivers only; real legs bind "
                      "per host and prove live with Stephanie",
    }


def department_status() -> dict[str, Any]:
    return {"department": "device_takeover",
            "specialists": specialist_registry()["count"],
            "capabilities": len(CAPABILITIES),
            "kinds": [k.value for k in DeviceKind],
            "metrics": metrics(),
            "evolution_targets": evolution_targets()}


def health() -> dict[str, Any]:
    qa = qa_self_check()
    return {"ok": qa["ok"], "checks": len(qa["checks"]),
            "failed": [c["check"] for c in qa["checks"]
                       if not c["ok"]]}


def doctor() -> dict[str, Any]:
    return {"status": department_status(), "health": health(),
            "sizing": sizing(),
            "owed": ["bind real driver/host legs per host kind",
                     "live proof with Stephanie per surface",
                     "owner enrollment UX on each host"]}


def handle(msg: dict[str, Any]) -> dict[str, Any]:
    action = str(msg.get("action", "health"))
    return run_device_takeover_department(
        action, profile=str(msg.get("profile", "")))


def run_device_takeover_department(action: str = "health", *,
                                   profile: str = "") -> dict[str, Any]:
    if action == "health":
        return health()
    if action == "status":
        return department_status()
    if action == "doctor":
        return doctor()
    if action == "matrix":
        return capability_matrix()
    if action == "sizing":
        return sizing(profile)
    if action == "benchmark":
        from .benchmark import run_benchmark
        return run_benchmark()
    if action == "example":
        from .deployment import stephanie_system_example
        return stephanie_system_example()
    if action == "self_proof":
        return self_proof()
    raise ValueError(f"unknown action {action!r}; use health/"
                     f"status/doctor/matrix/sizing/benchmark/"
                     f"example/self_proof")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="nomorals.device_takeover",
        description="Devon host-embodiment / device-takeover "
                    "department (fake legs; live proof owed)")
    parser.add_argument("--action", default="self_proof")
    parser.add_argument("--profile", default="")
    args = parser.parse_args(argv)
    out = run_device_takeover_department(args.action,
                                         profile=args.profile)
    print(json.dumps(out, indent=2, default=str))
    return 0 if out.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
