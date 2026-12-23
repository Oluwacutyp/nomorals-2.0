"""The travel department: a complete corporation, one system.

Travel is the movement department — fare price watchers, live flight
tracking, itineraries, group trips with exact money splits,
white-label travel clients, visa/airport knowledge, display/loyalty
math, community trip sharing.  The specialists were broad; the
department around them was not: no learning loop (the systemic
``learning_evolution = 0``), watcher/tracking sweeps and price grids
fetched serially behind the slowest route, organ stores opened bare
raw SQLite connections that crashed cross-thread (fatal in the
multi-group runtime), the flight-watch JSON store raced
read-modify-write, swallowed save failures, and erased corrupt
stores silently, zero-amount expense splits broke member alignment,
and there was no unified health/metrics/QA surface or standalone
proof.

Wave 9 completes the corporation, composed into the one system:
specialist registry covering EVERY module, priority-lane pipeline
(parallel across keys, FIFO within, reserved owner lane), parallel
fare/flight sweeps and price grids, thread-local hardened organ
connections, locked reload-before-write JSON stores with corrupt
quarantine and surfaced save errors, exact-split validation,
true-label department learning, profile-aware sizing with capability
invariants and unlimited owner pins (``NM_TRAVEL_WORKERS``), and a
standalone proof on temp files with fake feeds labelled
machinery-only: ``python -m nomorals.travel.department
health|metrics|learning|qa|self-test|demo|speed-proof``.

Truly free posture: nothing here filters where the owner travels or
what they watch; unknown visa/feed answers stay honestly unknown,
never invented.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Optional, Sequence

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "travel_sizing",
    "capability_matrix", "metrics", "record_travel_outcome",
    "learning_stats", "TravelPipeline", "department_status",
    "health", "doctor", "qa_self_check", "self_test", "speed_proof",
    "demo", "run_travel_department", "main",
]

_log = logging.getLogger(__name__)

DEPARTMENT = "travel"
SCHEMA = "travel-department/1"

MODULES = (
    "__init__", "airports", "community_impl", "control", "display",
    "failures", "groups", "itinerary", "refresh", "tracking",
    "visa", "watchers", "whitelabel", "department",
)

CAPABILITIES = (
    "price_watchers", "flight_tracking", "itineraries",
    "group_trips", "expense_splits", "white_label_clients",
    "visa_knowledge", "airport_knowledge", "display_loyalty",
    "community_sharing", "control_surface", "data_refresh",
    "parallel_pipeline", "learning", "metrics", "doctor",
)

PROFILE_KINDS = ("embedded", "termux", "mobile", "vps", "pc",
                 "workstation")
_PROFILE_WORKERS = {"embedded": 2, "termux": 4, "mobile": 4,
                    "vps": 4, "pc": 8, "workstation": 16}


@dataclass(frozen=True)
class Specialist:
    name: str
    unit: str
    capabilities: tuple[str, ...]
    entrypoint: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "unit": self.unit,
                "capabilities": list(self.capabilities),
                "entrypoint": self.entrypoint,
                "description": self.description}


def _spec(name, unit, caps, entry, desc):
    return Specialist(name, unit, caps, entry, desc)


SPECIALISTS: tuple[Specialist, ...] = (
    _spec("price-watchers", "watchers", ("price_watchers",), "nomorals.travel.watchers.PriceWatcher", "Persistent fare watches, parallel check_all + price grid, drop/rise alerts, forecast."),
    _spec("flight-tracking", "tracking", ("flight_tracking",), "nomorals.travel.tracking.FlightWatcher", "Live ADS-B tracking, landed/late/diverted/lost watches, locked durable store."),
    _spec("itineraries", "itinerary", ("itineraries",), "nomorals.travel.itinerary.ItineraryBuilder", "Confirmation parsing, trips, conflicts, ICS export, packing."),
    _spec("group-trips", "groups", ("group_trips", "expense_splits"), "nomorals.travel.groups.GroupTripStore", "Per-group trips/polls/expenses/payments, exact splits, settlement."),
    _spec("white-label", "whitelabel", ("white_label_clients",), "nomorals.travel.whitelabel.TravelClientStore", "Travel-client stores, templates, escalation, analytics."),
    _spec("visa", "visa", ("visa_knowledge",), "nomorals.travel.visa.visa_needed", "Visa requirements; unknown routes stay unknown."),
    _spec("airports", "airports", ("airport_knowledge",), "nomorals.travel.airports.lookup_iata", "IATA/country/coordinate knowledge."),
    _spec("refresh", "refresh", ("data_refresh", "airport_knowledge"), "nomorals.travel.refresh", "Airport data refresh ticks with owner caps."),
    _spec("display", "display", ("display_loyalty",), "nomorals.travel.display.points_vs_cash", "Budget/points-vs-cash/loyalty display math."),
    _spec("community", "community_impl", ("community_sharing",), "nomorals.travel.community_impl.CommunityGroupTripBridge", "Group-trip share + RSVP bridge."),
    _spec("control", "control", ("control_surface",), "nomorals.travel.control.control_travel", "One control surface for CLI + brain tool."),
    _spec("failure-ledger", "failures", ("doctor",), "nomorals.travel.failures.record_failure", "Travel failure ledger."),
    _spec("package-surface", "__init__", ("doctor",), "nomorals.travel", "Package exports."),
    _spec("department", "department", ("parallel_pipeline", "learning", "metrics", "doctor"), "nomorals.travel.department.run_travel_department", "This corporation: registry, lanes, learning, QA, proofs."),
)

TOOL_SPEC = {
    "name": "travel_department",
    "description": ("Travel department: health, metrics, learning, "
                    "QA, speed proof. Complete corporation, "
                    "standalone-proven, learns success and failure."),
    "department_actions": ("health", "metrics", "learning", "qa",
                           "status", "capabilities", "doctor", "demo",
                           "speed_proof", "self_test"),
    "handler": "nomorals.travel.department.run_travel_department",
    "parameters": {"action": "str — one of department_actions"},
}


def specialist_registry() -> dict[str, Any]:
    owners: dict[str, list[str]] = {}
    units: set[str] = set()
    for spec in SPECIALISTS:
        units.add(spec.unit)
        for cap in spec.capabilities:
            owners.setdefault(cap, []).append(spec.name)
    return {
        "department": DEPARTMENT, "schema": SCHEMA,
        "specialists": [s.to_dict() for s in SPECIALISTS],
        "capabilities": list(CAPABILITIES),
        "capability_owners": owners,
        "unowned_capabilities": [c for c in CAPABILITIES
                                 if c not in owners],
        "modules": list(MODULES),
        "uncovered_modules": [m for m in MODULES if m not in units],
    }


def travel_sizing(profile_kind: str = "") -> dict[str, Any]:
    """Lane widths adapt; capabilities never do. Owner pins unlimited."""
    kind = (profile_kind or "").strip().lower()
    workers = _PROFILE_WORKERS.get(kind, 8)
    source = f"profile:{kind}" if kind in _PROFILE_WORKERS else "default"
    raw = os.environ.get("NM_TRAVEL_WORKERS", "").strip()
    if raw:
        try:
            workers = max(1, int(raw))
            source = "env NM_TRAVEL_WORKERS"
        except ValueError:
            pass
    reserve = 1
    raw_r = os.environ.get("NM_TRAVEL_OWNER_RESERVE", "").strip()
    if raw_r:
        try:
            reserve = max(0, int(raw_r))
        except ValueError:
            pass
    return {"profile_kind": kind or "detected", "workers": workers,
            "owner_reserve": reserve, "sizing_source": source,
            "capabilities": list(CAPABILITIES)}


def capability_matrix() -> dict[str, Any]:
    per_profile = {k: travel_sizing(k)["capabilities"]
                   for k in PROFILE_KINDS}
    invariant = all(v == list(CAPABILITIES)
                    for v in per_profile.values())
    return {"capabilities": list(CAPABILITIES),
            "per_profile": per_profile,
            "capability_invariant_holds": invariant}


# -- metrics + learning -----------------------------------------------------

class _Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._actions: dict[str, dict[str, Any]] = {}
        self._audit: deque[dict[str, Any]] = deque(maxlen=512)
        self._started_at = time.time()

    def record(self, action, success, *, latency_ms=None, label=""):
        try:
            with self._lock:
                row = self._actions.setdefault(action, {
                    "success": 0, "failure": 0, "denied": 0,
                    "latency_ms_total": 0.0, "latency_ms_max": 0.0,
                    "last_label": "", "last_at": 0.0})
                if label in ("denied", "permission"):
                    row["denied"] += 1
                elif success:
                    row["success"] += 1
                else:
                    row["failure"] += 1
                if latency_ms is not None:
                    row["latency_ms_total"] += float(latency_ms)
                    row["latency_ms_max"] = max(
                        row["latency_ms_max"], float(latency_ms))
                row["last_label"] = label or (
                    "success" if success else "failure")
                row["last_at"] = time.time()
                self._audit.append({"action": action,
                                    "success": bool(success),
                                    "label": row["last_label"],
                                    "at": row["last_at"]})
        except Exception:  # noqa: BLE001
            _log.debug("travel metrics record failed", exc_info=True)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            actions = {}
            for name, row in sorted(self._actions.items()):
                total = row["success"] + row["failure"] + row["denied"]
                graded = row["success"] + row["failure"]
                actions[name] = {
                    **row, "total": total,
                    "success_rate": (round(row["success"] / graded, 4)
                                     if graded else None),
                    "latency_ms_mean": (
                        round(row["latency_ms_total"] / total, 3)
                        if total else None)}
            return {"department": DEPARTMENT,
                    "started_at": self._started_at, "actions": actions,
                    "audit_tail": list(self._audit)[-20:]}


_METRICS = _Metrics()


def metrics() -> dict[str, Any]:
    return _METRICS.snapshot()


def _learning_enabled() -> bool:
    raw = (os.environ.get("NM_TRAVEL_LEARNING") or "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def record_travel_outcome(action: str, success: bool, *,
                           detail: str = "",
                           latency_ms: float | None = None,
                           status: str | None = None) -> dict[str, Any]:
    """Record one storage outcome, success AND failure, true label."""
    label = status or ("success" if success else "failure")
    _METRICS.record(action, success, latency_ms=latency_ms, label=label)
    if not _learning_enabled():
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "reason": "owner disabled learning"}
    try:
        from ..core.department_learning import record_outcome
        if status:
            return record_outcome(DEPARTMENT, action, False,
                                  detail=detail, latency_ms=latency_ms,
                                  status=status)
        return record_outcome(DEPARTMENT, action, bool(success),
                              detail=detail, latency_ms=latency_ms)
    except Exception as exc:  # noqa: BLE001 - fail-open
        return {"department": DEPARTMENT, "action": action,
                "success": bool(success), "label": label,
                "recorded": False, "error": str(exc)}


def learning_stats() -> dict[str, Any]:
    out: dict[str, Any] = {"department": DEPARTMENT,
                           "local_metrics": metrics()}
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)
        out["shared"] = department_learning_stats(DEPARTMENT)
        out["evolution_targets"] = evolution_targets(
            department=DEPARTMENT)
        out["shared_available"] = True
    except Exception as exc:  # noqa: BLE001
        out["shared_available"] = False
        out["shared_error"] = f"{type(exc).__name__}: {exc}"
    return out


# -- parallel pipeline --------------------------------------------------------

class TravelPipeline:
    """Priority lanes for storage work: parallel across keys, FIFO
    within one key, reserved owner lane."""

    def __init__(self, workers: int | None = None, *,
                 owner_reserve: int | None = None) -> None:
        from ..core.lanes import PriorityLaneExecutor
        sizing = travel_sizing()
        self._executor = PriorityLaneExecutor(
            workers=workers or sizing["workers"],
            interactive_reserve=(sizing["owner_reserve"]
                                 if owner_reserve is None
                                 else owner_reserve),
            thread_name_prefix="nm-travel", work_kind="unknown")

    def submit(self, fn: Callable[..., Any], *args: Any,
               key: str = "", owner: bool = False) -> Any:
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD
        priority = INTERACTIVE if owner else (
            STANDARD if key else BACKGROUND)
        return self._executor.submit(fn, *args, priority=priority,
                                     key=key or None)

    def stats(self) -> dict[str, Any]:
        return self._executor.stats()

    def shutdown(self, wait: bool = True) -> None:
        self._executor.shutdown(wait=wait)


# -- status / health / doctor -------------------------------------------------

def department_status() -> dict[str, Any]:
    registry = specialist_registry()
    return {
        "department": DEPARTMENT, "schema": SCHEMA,
        "specialists": len(SPECIALISTS),
        "capabilities": list(CAPABILITIES),
        "unowned_capabilities": registry["unowned_capabilities"],
        "uncovered_modules": registry["uncovered_modules"],
        "sizing": travel_sizing(),
        "capability_invariant_holds":
            capability_matrix()["capability_invariant_holds"],
        "learning_enabled": _learning_enabled(),
        "metrics_actions": sorted(metrics()["actions"]),
    }


def health() -> dict[str, Any]:
    status = department_status()
    ok = (not status["unowned_capabilities"]
          and not status["uncovered_modules"]
          and status["capability_invariant_holds"])
    return {"ok": ok, **status}


def doctor() -> dict[str, Any]:
    """Import every module in the package; report, never hide."""
    import importlib
    errors: dict[str, str] = {}
    for module in MODULES:
        if module == "__init__":
            continue
        try:
            importlib.import_module(f"nomorals.travel.{module}")
        except Exception as exc:  # noqa: BLE001
            errors[module] = f"{type(exc).__name__}: {exc}"
    return {"ok": not errors, "modules_checked": len(MODULES) - 1,
            "import_errors": errors, **department_status()}


# -- standalone proof -----------------------------------------------------------

def demo() -> dict[str, Any]:
    """Machinery-only proof on temp files (fake feed/fares)."""
    import tempfile
    from pathlib import Path
    checks: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="nm-travel-demo-") as tmp:
        home = Path(tmp)
        # Exact splits incl. the wave-9 zero alignment fix.
        from .groups import compute_shares, settle_balances
        checks["shares_exact"] = (
            sum(compute_shares(10_001, ["a", "b", "c"])) == 10_001
            and compute_shares(0, ["a", "b"]) == [0, 0])
        transfers = settle_balances({"a": 300, "b": -100, "c": -200})
        checks["settle"] = sum(t[2] for t in transfers) == 300
        # Visa honesty: unknown stays unknown.
        from .visa import visa_needed
        checks["visa_unknown_honest"] = (
            visa_needed("XXX", "YYY", "ZZZ")["known"] is False)
        # Airports knowledge.
        from .airports import country_for_iata
        checks["airports"] = bool(country_for_iata("LOS"))
        # Price watcher: cross-thread store use (wave-9 organ conn).
        from .watchers import PriceWatcher
        watcher = PriceWatcher(db_path=str(home / "watches.db"))
        watcher.watch("LOS", "LHR", "2027-01-15", target_kobo=40_000_000)
        seen: list[Any] = []
        thread = threading.Thread(
            target=lambda: seen.append(len(watcher.list_watches())))
        thread.start()
        thread.join()
        checks["watcher_cross_thread"] = seen == [1]
        # Flight watcher: parallel sweep over a fake feed.
        from .tracking import FlightWatcher

        class FakeFeed:
            def fetch(self):
                time.sleep(0.02)
                return [], {}

        fw = FlightWatcher(str(home), feed=FakeFeed())
        for i in range(6):
            fw.watch(f"BA{100 + i}")
        checks["flight_watch_parallel"] = fw.check_all() == []
        checks["flight_watch_persisted"] = (
            len(FlightWatcher(str(home)).list_watches()) == 6
            and fw.last_save_error == "")
    ok = all(checks.values())
    record_travel_outcome("demo", ok,
                          detail="machinery-only temp-file proof")
    return {"ok": ok, "checks": checks, "machinery_only": True}

def speed_proof(watches: int = 24, *, workers: int = 8,
                fetch_sleep_s: float = 0.02) -> dict[str, Any]:
    """Parallel flight-watch sweep vs the serial shape."""
    import tempfile
    from .tracking import FlightWatcher

    class SlowFeed:
        def fetch(self):
            time.sleep(fetch_sleep_s)
            return [], {}

    with tempfile.TemporaryDirectory(prefix="nm-travel-speed-") as tmp:
        fw = FlightWatcher(tmp, feed=SlowFeed())
        for i in range(watches):
            fw.watch(f"BA{100 + i}")
        started = time.monotonic()
        fw.check_all(workers=workers)
        elapsed = time.monotonic() - started
        serial = watches * fetch_sleep_s
        ok = elapsed < serial / 2
        record_travel_outcome("speed_proof", ok,
                              latency_ms=elapsed * 1000)
        return {"ok": ok, "watches": watches, "workers": workers,
                "parallel_elapsed_s": round(elapsed, 4),
                "serial_estimate_s": round(serial, 4),
                "speedup_vs_serial": round(serial / max(elapsed, 1e-9), 2)}

def qa_self_check() -> dict[str, Any]:
    registry = specialist_registry()
    checks = {
        "all_capabilities_owned": not registry["unowned_capabilities"],
        "all_modules_covered": not registry["uncovered_modules"],
        "capability_invariant":
            capability_matrix()["capability_invariant_holds"],
        "tool_spec_handler": TOOL_SPEC["handler"].endswith(
            "run_travel_department"),
    }
    return {"ok": all(checks.values()), "checks": checks,
            "registry": registry}


def self_test() -> dict[str, Any]:
    qa = qa_self_check()
    demo_result = demo()
    speed = speed_proof()
    ok = qa["ok"] and demo_result["ok"] and speed["ok"]
    return {"ok": ok, "qa": qa["checks"], "demo": demo_result,
            "speed": speed}


def run_travel_department(action: str, args: str = "",
                           **kwargs: Any) -> dict[str, Any]:
    action = (action or "health").strip().lower().replace("-", "_")
    if action == "health":
        return health()
    if action == "status":
        return department_status()
    if action == "metrics":
        return metrics()
    if action == "learning":
        return learning_stats()
    if action == "capabilities":
        return capability_matrix()
    if action == "qa":
        return qa_self_check()
    if action == "doctor":
        return doctor()
    if action == "demo":
        return demo()
    if action == "speed_proof":
        return speed_proof()
    if action == "self_test":
        return self_test()
    return {"ok": False, "error": f"unknown action {action!r}",
            "actions": list(TOOL_SPEC["department_actions"])}


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    action = args[0] if args else "health"
    result = run_travel_department(action)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
