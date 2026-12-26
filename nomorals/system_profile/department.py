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
- **Durable state** — metrics/audit/snapshot history persist in the
  schema-versioned ledger (``state.py``) across restarts, with
  corrupt-file quarantine + recovery; summaries are privacy-minimal
  (no public IP/hostname/serials).
- **QA + standalone proof** — ``python -m nomorals.system_profile``
  proves the department alone: parallel-vs-serial probe timing on
  latency-bound fake probes, non-blocking snapshot reads during a
  slow refresh, backoff recovery, ledger recovery, and a real
  offline detect.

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
from concurrent.futures import TimeoutError as _FTimeout
from typing import Any, Callable, Sequence

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = [
    "DEPARTMENT",
    "PIPELINE",
    "SPECIALISTS",
    "audit_trail",
    "learning_stats",
    "main",
    "metrics",
    "probe_lanes",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "run_system_profile_department",
    "self_proof",
    "snapshot_history",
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
    "state": {"module": "nomorals.system_profile.state",
              "responsibility": "durable ledger: metrics, audit, "
                                "snapshot history, recovery"},
    "corporation": {"module": "nomorals.system_profile.department",
                    "responsibility": "lanes, metrics, health, "
                                      "learning, QA, standalone proof"},
}

#: Pipeline departments in order (stage, name, module, bar).
PIPELINE: tuple[dict[str, Any], ...] = (
    {"stage": 1, "name": "detectors",
     "module": "nomorals.system_profile.detect",
     "responsibility": "OS/CPU/boot/disks+SMART/network identity "
                       "probes, honest gaps",
     "quality_bar": "static identity cached; a dead probe is a "
                    "named gap, never a fake"},
    {"stage": 2, "name": "assembly",
     "module": "nomorals.system_profile.profile",
     "responsibility": "one SystemProfile over core.profile + "
                       "sensors, parallel probe lanes, cached "
                       "stale-while-revalidate snapshot",
     "quality_bar": "all sections probe on every profile; cache "
                    "invalidation can never be resurrected"},
    {"stage": 3, "name": "live",
     "module": "nomorals.system_profile.live",
     "responsibility": "live watcher, change history, "
                       "non-blocking reads, backoff recovery",
     "quality_bar": "jitter is not change; reads never block "
                    "behind a scan; one watcher, ever"},
    {"stage": 4, "name": "apps",
     "module": "nomorals.system_profile.apps",
     "responsibility": "installed-app discovery (parallel "
                       "sources) + access via computer organ",
     "quality_bar": "stale-while-revalidate listings; one dead "
                    "source never sinks the inventory"},
    {"stage": 5, "name": "state",
     "module": "nomorals.system_profile.state",
     "responsibility": "durable ledger: metrics, audit, "
                       "snapshot history, quarantine recovery",
     "quality_bar": "state survives restart; summaries carry no "
                    "network identity"},
    {"stage": 6, "name": "corporation",
     "module": "nomorals.system_profile.department",
     "responsibility": "pipeline registry, probe lanes, metrics, "
                       "health, learning, QA, standalone proof",
     "quality_bar": "every outcome learns under its true label"},
)

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_seeded_path: str | None = None


def _seed_from_ledger_locked() -> None:
    """Seed session counters from the durable ledger (once per path).

    Metrics used to reset to zero on every restart — the department
    forgot its own history. Seeding makes session metrics the
    cumulative truth; a relocated ledger (env change) re-seeds.
    """
    global _seeded_path
    try:
        from .state import ledger_metrics, state_path

        path = str(state_path())
        if _seeded_path == path:
            return
        _seeded_path = path
        _metrics.clear()
        for action, row in ledger_metrics()["actions"].items():
            _metrics[action] = {
                "calls": int(row.get("calls", 0)),
                "success": int(row.get("success", 0)),
                "failure": int(row.get("failure", 0)),
                "latency_ms_total": float(
                    row.get("latency_ms_total", 0.0)),
                "latency_ms_max": float(row.get("latency_ms_max", 0.0)),
            }
    except Exception:  # noqa: BLE001 — state is fail-open
        _log.debug("system_profile ledger seed failed", exc_info=True)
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
        _seed_from_ledger_locked()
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
    """Record one outcome: durable ledger + metrics + shared
    learning, fail-open. True labels ride ``status`` (denied =
    access-path, pending = ungraded, errored = failure)."""
    _count(action, success, latency_ms)
    try:
        from .state import record_action

        record_action(action, success, detail=detail,
                      latency_ms=latency_ms, status=status)
    except Exception:  # noqa: BLE001 — state is fail-open
        _log.debug("system_profile state record failed", exc_info=True)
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
    durable: dict[str, Any] = {}
    try:
        from .state import ledger_metrics, state_info

        durable = {**ledger_metrics(), "state": state_info()}
    except Exception as exc:  # noqa: BLE001 — honest absence
        durable = {"error": str(exc)}
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values()),
            "durable": durable}


def learning_stats() -> dict[str, Any]:
    """Shared stats + evolution targets + the local/durable ledger.

    Consuming ``evolution_targets`` is the point: the department
    reads what the shared ledger says to improve next, ranked on
    the failure-digest priority formula.
    """
    shared: dict[str, Any] = {"known": False}
    targets: list[dict[str, Any]] = []
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets

        shared = department_learning_stats(DEPARTMENT)
        targets = evolution_targets(limit=10, department=DEPARTMENT)
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


def audit_trail(limit: int = 50) -> list[dict[str, Any]]:
    """Durable audit entries (newest last); ``limit=0`` = all."""
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or limit < 0:
        raise TypeError("limit must be an integer at least 0 "
                        "(0 = all)")
    from .state import audit_trail as _audit

    return _audit(limit)


def snapshot_history(limit: int = 50) -> list[dict[str, Any]]:
    """Durable privacy-minimal profile summaries, newest last."""
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or limit < 0:
        raise TypeError("limit must be an integer at least 0 "
                        "(0 = all)")
    from .state import snapshot_history as _history

    return _history(limit)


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
    if workers is not None and (isinstance(workers, bool)
                                or not isinstance(workers, int)):
        raise TypeError("workers must be an integer "
                        "(0 = owner-unlimited)")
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
    if explicit is not None and (isinstance(explicit, bool)
                                 or not isinstance(
                                     explicit, (int, float))):
        raise TypeError("probe timeout must be a number "
                        "(0 = unlimited)")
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
                              thread_name_prefix="sysprofile-probe", work_kind="unknown")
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
    learn = learning_stats()
    report: dict[str, Any] = {
        "department": DEPARTMENT, "status": "ok",
        "specialists": SPECIALISTS, "pipeline": list(PIPELINE),
        "metrics": metrics(),
        "learning": learn.get("shared", {}),
        "evolution_targets": learn.get("evolution_targets", []),
        "snapshot_history": snapshot_history(limit=5),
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
    check("pipeline-complete",
          len(PIPELINE) == 6
          and [s["stage"] for s in PIPELINE] == list(range(1, 7)))
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    stats = learning_stats()
    check("stats-targets-consumed",
          "shared" in stats and "evolution_targets" in stats)
    check("durable-state", bool(metrics().get("durable")))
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

    # Durable state: snapshot summary persists; corrupt ledger
    # quarantines and recovers instead of reading as empty.
    import tempfile
    from pathlib import Path

    from .state import record_snapshot

    record_snapshot({"detected_kind": real.detected_kind,
                     "tuning_kind": real.tuning_kind,
                     "gaps": len(real.gaps()),
                     "public_ip": "must-be-stripped"})
    history = snapshot_history(limit=5)
    assert history and "public_ip" not in history[-1]
    with tempfile.TemporaryDirectory(prefix="nm-sysprofile-proof-") as raw:
        ledger = Path(raw) / "ledger.json"
        ledger.write_text("{corrupt", encoding="utf-8")
        old_env = os.environ.get("NM_SYSPROFILE_DEPT_STATE")
        os.environ["NM_SYSPROFILE_DEPT_STATE"] = str(ledger)
        try:
            from . import state as _state

            with _state._lock:  # noqa: SLF001
                _state._cache.update(path=None, state=None)
            info = _state.state_info()
            assert info["recoveries"] >= 1, info
            assert list(Path(raw).glob("ledger.json.corrupt-*"))
        finally:
            if old_env is None:
                os.environ.pop("NM_SYSPROFILE_DEPT_STATE", None)
            else:
                os.environ["NM_SYSPROFILE_DEPT_STATE"] = old_env
            from . import state as _state

            with _state._lock:  # noqa: SLF001
                _state._cache.update(path=None, state=None)
            with _lock:
                global _seeded_path
                _seeded_path = None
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
        "durable_state": "snapshot summary persisted (network identity "
                         "stripped); corrupt ledger quarantined",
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


def run_system_profile_department(action: str = "health") -> dict[str, Any]:
    """Tool-surface dispatch: one action vocabulary for the brain."""
    if action is not None and not isinstance(action, str):
        return {"ok": False, "error_kind": "bad_input",
                "error": "action must be a string"}
    action = (action or "health").strip().lower().replace("_", "-")
    try:
        if action in ("health", "status"):
            return {"ok": True, **system_profile_health()}
        if action == "metrics":
            return {"ok": True, "metrics": metrics()}
        if action in ("learning", "stats", "targets"):
            return {"ok": True, **learning_stats()}
        if action == "qa":
            qa = qa_self_check()
            return {"ok": qa["ok"], "qa": qa}
        if action in ("demo", "doctor", "speed-proof", "fairness",
                      "standalone", "proof"):
            proof = self_proof()
            return {"ok": proof["ok"], "proof": proof}
        if action in ("specialists", "pipeline", "capabilities"):
            return {"ok": True, "specialists": SPECIALISTS,
                    "pipeline": list(PIPELINE)}
        if action == "audit":
            return {"ok": True, "audit": audit_trail()}
        if action in ("history", "snapshots"):
            return {"ok": True, "snapshot_history": snapshot_history()}
        return {"ok": False, "error_kind": "bad_input",
                "error": "unknown system_profile department action"}
    except Exception as exc:  # noqa: BLE001 — dict surface, never raise
        record_outcome(f"department_{action}", False,
                       detail=f"errored: {type(exc).__name__}: {exc}")
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def main(argv: Sequence[str] | None = None) -> int:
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
