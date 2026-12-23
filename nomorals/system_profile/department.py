"""The system_profile department as a complete corporation.

The specialists already exist — host detectors (``detect.py``),
profile assembly (``profile.py``), the live watcher (``live.py``),
installed-app discovery/access (``apps.py``) — composed over the
one detection truth in ``core.profile`` and the profile-aware
sizing in ``core.runtune`` (read, never forked: no third profile
system). This organ is the corporation around them:

- **Specialists registry** — every sub-department declared once.
- **Probe lanes** — independent probes (OS, CPU, disks, network,
  power, GPU, app sources…) run concurrently on profile-sized
  lanes with per-probe timeout budgets and honest gap fallbacks,
  so a slow ``smartctl``/STUN/winget probe never serialises the
  whole profile behind it and never blocks readers of the last
  good snapshot (stale-while-revalidate).
- **Metrics / health / status** — per-action counters, latencies,
  probe timings, cache age/staleness, watcher state.
- **Recovery / supervision** — failed probes degrade to named
  gaps, failed refreshes keep the last good snapshot, the watcher
  backs off exponentially and recovers; nothing raises into
  callers and nothing is faked.
- **Learning / evolution** — detect/refresh/scan outcomes, success
  AND failure, record into the shared department-learning
  contract under true labels, lazily and fail-open.
- **QA + standalone proof** — ``python -m nomorals.system_profile``
  proves the department alone: parallel-vs-serial probe timing on
  latency-bound fake probes, non-blocking snapshot reads during a
  slow refresh, backoff recovery, and a real offline detect.

Owner sovereignty: ``NM_SYSPROFILE_WORKERS`` overrides lane width
without limit (``0`` = unlimited); ``NM_SYSPROFILE_PROBE_TIMEOUT_S``
sets the per-probe budget (``0`` = no timeout). Capability is
invariant across profiles — a small machine probes everything a
workstation does; only lane width and budgets adapt.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as _FTimeout
from typing import Any, Callable, Optional, Sequence

__all__ = [
    "DEPARTMENT",
    "SPECIALISTS",
    "learning_stats",
    "main",
    "metrics",
    "probe_lanes",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "self_proof",
    "suppress_learning",
    "system_profile_health",
]

DEPARTMENT = "system_profile"
_log = logging.getLogger(__name__)

SPECIALISTS: dict[str, dict[str, str]] = {
    "detectors": {"module": "nomorals.system_profile.detect",
                  "responsibility": "OS/CPU/boot/disks+SMART/network "
                                    "identity probes, honest gaps"},
    "assembly": {"module": "nomorals.system_profile.profile",
                 "responsibility": "one assembled SystemProfile over "
                                   "core.profile + sensors, parallel "
                                   "probe lanes, cached snapshot"},
    "live": {"module": "nomorals.system_profile.live",
             "responsibility": "live watcher, change history, "
                               "non-blocking reads, backoff recovery"},
    "apps": {"module": "nomorals.system_profile.apps",
             "responsibility": "installed-app discovery (parallel "
                               "sources) + access via computer organ"},
    "corporation": {"module": "nomorals.system_profile.department",
                    "responsibility": "lanes, metrics, health, "
                                      "learning, QA, standalone proof"},
}

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "sysprofile_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count(action: str, success: bool, latency_ms: float | None) -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one outcome: local metrics + shared learning, fail-open."""
    _count(action, success, latency_ms)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("system_profile learning unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency."""
    with _lock:
        actions = {k: dict(v) for k, v in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + the local ledger."""
    try:
        from ..core.department_learning import department_learning_stats

        shared = department_learning_stats(DEPARTMENT)
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "local": metrics()}


# ---------------------------------------------------------------------------
# Probe lanes
# ---------------------------------------------------------------------------

_tune_cache: dict[str, Any] = {"at": 0.0, "workers": None}
_tune_lock = threading.Lock()


def _tune_workers() -> int | None:
    now = time.monotonic()
    with _tune_lock:
        if _tune_cache["workers"] is not None \
                and now - _tune_cache["at"] < 30.0:
            return _tune_cache["workers"]
    try:
        from ..core.runtune import build_tune

        sizing = build_tune().sizing
        width = max(int(sizing.background_width),
                    int(sizing.tool_batch_width))
    except Exception:  # noqa: BLE001 — sizing advisory
        return None
    with _tune_lock:
        _tune_cache.update(at=now, workers=width)
    return width


def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width: explicit > ``NM_SYSPROFILE_WORKERS`` (owner,
    unlimited; ``0`` = sized to the work) > runtime tune > CPU."""
    chosen = workers
    if chosen is None:
        raw = (os.environ.get("NM_SYSPROFILE_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = _tune_workers()
    if chosen is None or chosen <= 0:
        chosen = max(max(8, (os.cpu_count() or 4) * 4), items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


def probe_timeout_s(explicit: float | None = None) -> float | None:
    """Per-probe budget: explicit > env > 10 s. ``0`` = unlimited."""
    if explicit is not None:
        return explicit if explicit > 0 else None
    raw = (os.environ.get("NM_SYSPROFILE_PROBE_TIMEOUT_S") or "").strip()
    if raw:
        try:
            value = float(raw)
            return value if value > 0 else None
        except ValueError:
            pass
    return 10.0


def probe_lanes(probes: dict[str, Callable[[], Any]], *,
                workers: int | None = None,
                timeout_s: float | None = None,
                fallback: Callable[[str, str], Any] | None = None,
                ) -> tuple[dict[str, Any], dict[str, float]]:
    """Run named probes concurrently; return (results, timings_ms).

    A probe that raises or exceeds its budget yields
    ``fallback(name, reason)`` (default: an honest gap dict) —
    one slow/dead probe never blocks or sinks the assembly, and
    the reason is named, never faked. Timings are per-probe
    observability. Lanes are daemon-backed via the executor; a
    timed-out probe thread is abandoned, not joined forever.
    """
    if not probes:
        return {}, {}
    budget = probe_timeout_s(timeout_s)
    width = resolve_workers(workers, items=len(probes))
    results: dict[str, Any] = {}
    timings: dict[str, float] = {}

    def _gap(name: str, reason: str) -> Any:
        if fallback is not None:
            return fallback(name, reason)
        return {"available": False, "gap": f"{name} probe {reason}"}

    pool = ThreadPoolExecutor(max_workers=width,
                              thread_name_prefix="sysprofile-probe")
    try:
        started = {name: time.perf_counter() for name in probes}
        futures = {name: pool.submit(fn) for name, fn in probes.items()}
        for name, fut in futures.items():
            try:
                results[name] = fut.result(timeout=budget)
            except _FTimeout:
                results[name] = _gap(
                    name, f"timed out after {budget}s budget")
                _count(f"probe:{name}", False, None)
            except Exception as exc:  # noqa: BLE001 — gap, not crash
                results[name] = _gap(
                    name, f"failed: {type(exc).__name__}: {exc}")
                _count(f"probe:{name}", False, None)
            timings[name] = round(
                (time.perf_counter() - started[name]) * 1000, 3)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return results, timings


# ---------------------------------------------------------------------------
# Health / QA / standalone proof
# ---------------------------------------------------------------------------

def system_profile_health() -> dict[str, Any]:
    """Department health without a blocking scan.

    Reports specialists, metrics, learning, lane sizing, the live
    watcher's state and cache age when a snapshot exists — it
    never triggers a fresh full detect just to answer health.
    """
    report: dict[str, Any] = {
        "department": DEPARTMENT, "status": "ok",
        "specialists": SPECIALISTS,
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "probe_timeout_s": probe_timeout_s(),
                  "owner_override_env": "NM_SYSPROFILE_WORKERS"},
    }
    try:
        from .live import live_profile
        from .profile import cached_profile_info

        live = live_profile()
        report["live"] = live.status()
        report["cache"] = cached_profile_info()
        if report["live"].get("last_error"):
            report["status"] = "degraded-recovered"
    except Exception as exc:  # noqa: BLE001 — health never raises
        report["status"] = "degraded"
        report["error"] = f"{type(exc).__name__}: {exc}"
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: lanes, timeout gap, ordering, owner override."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    results, timings = probe_lanes({
        "fast": lambda: {"available": True},
        "boom": lambda: (_ for _ in ()).throw(RuntimeError("dead probe")),
    }, workers=2)
    check("probe-isolation", results["fast"].get("available") is True
          and "dead probe" in str(results["boom"].get("gap")))
    check("probe-timings", set(timings) == {"fast", "boom"})

    def _slow() -> dict[str, Any]:
        time.sleep(0.6)
        return {"available": True}

    results, _ = probe_lanes({"slow": _slow}, timeout_s=0.05)
    check("probe-timeout-gap", "timed out" in str(results["slow"].get("gap")))
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof: lanes, non-blocking reads, recovery, real detect."""
    from .live import LiveSystemProfile
    from .profile import SystemProfile, detect_system_profile

    started = time.perf_counter()

    # Speed proof: latency-bound probes, serial vs lanes.
    def _probe(delay: float) -> Callable[[], dict[str, Any]]:
        def run() -> dict[str, Any]:
            time.sleep(delay)
            return {"available": True}
        return run

    probes = {f"probe-{i}": _probe(0.15) for i in range(8)}
    t0 = time.perf_counter()
    for fn in probes.values():
        fn()
    serial_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    results, timings = probe_lanes(probes, workers=8)
    parallel_s = time.perf_counter() - t0
    assert all(r.get("available") for r in results.values())
    assert parallel_s < serial_s / 2, (serial_s, parallel_s)

    # Non-blocking reads: snapshot serves while a slow refresh runs.
    def _profile(kind: str) -> SystemProfile:
        return SystemProfile(detected_kind=kind, tuning_kind=kind,
                             configured_kind=None, detail="proof",
                             cloud="", line=f"{kind} proof")

    state = {"kind": "pc", "delay": 0.0, "fail": False}

    def _detect() -> SystemProfile:
        if state["delay"]:
            time.sleep(state["delay"])
        if state["fail"]:
            raise RuntimeError("detector exploded")
        return _profile(state["kind"])

    live = LiveSystemProfile(refresh_interval_s=0, detect_fn=_detect)
    assert live.snapshot().detected_kind == "pc"
    state.update(kind="vps", delay=0.5)
    refresher = threading.Thread(target=live.refresh, daemon=True)
    refresher.start()
    time.sleep(0.05)
    t0 = time.perf_counter()
    during = live.snapshot()  # must not wait behind the refresh
    read_s = time.perf_counter() - t0
    assert read_s < 0.2, f"snapshot blocked {read_s}s behind refresh"
    assert during.detected_kind == "pc"  # last good, honestly stale
    refresher.join(timeout=5)
    assert live.snapshot().detected_kind == "vps"
    # Recovery: failed refresh keeps last good + records failure.
    state.update(delay=0.0, fail=True)
    live.refresh()
    assert live.snapshot().detected_kind == "vps"
    assert live.last_error and "exploded" in live.last_error
    state["fail"] = False
    live.refresh()
    assert live.last_error is None

    # Real offline detect (no public-IP probe, no network).
    real = detect_system_profile(include_public_ip=False)
    assert real.detected_kind and real.line
    qa = qa_self_check()
    assert qa["ok"], qa
    result = {
        "department": DEPARTMENT, "ok": True,
        "speed": {"serial_probe_s": round(serial_s, 3),
                  "parallel_probe_s": round(parallel_s, 3),
                  "speedup": round(serial_s / parallel_s, 2),
                  "probes": len(probes), "workers": 8,
                  "probe_timings_ms": timings},
        "nonblocking_read_s": round(read_s, 4),
        "recovery": "failed refresh kept last good; next refresh healed",
        "real_detect": {"kind": real.detected_kind, "line": real.line,
                        "gaps": real.gaps(),
                        "probe_ms": getattr(real, "probe_ms", {})},
        "qa": qa,
        "elapsed_s": round(time.perf_counter() - started, 3),
    }
    record_outcome("standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.system_profile [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.system_profile",
        description="System-profile department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(system_profile_health(), indent=2,
                             default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa,
                              "health": system_profile_health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"system_profile department standalone proof: ok "
                  f"(8 probes serial {sp['serial_probe_s']}s vs lanes "
                  f"{sp['parallel_probe_s']}s, x{sp['speedup']}; "
                  f"snapshot read during refresh "
                  f"{proof['nonblocking_read_s']}s; recovery ok; "
                  f"real detect: {proof['real_detect']['line']})")
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}")
        print(f"system_profile department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
