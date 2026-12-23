"""The sources department as a complete corporation.

Specialists: software catalogue (``software.py``), outage
watchtower (``watchtower.py``), free-learning collection
(``learning.py``), shared store/lanes/learning layer
(``store.py``).  This organ is the corporation around them —
registry, health/status/metrics across all three stores, a
parallel refresh pipeline (watchtower tick + learning health +
catalogue census run as independent departments, never a single-file
queue), recovery reporting (quarantined stores, save failures),
learning consumption, and standalone QA proof.

Speed posture: probes, health refreshes and live-search rungs run
on priority lanes with per-key ordering and a reserved
owner-interactive lane; batch merges are one durable write.
Profile-aware width, unlimited owner override, capability
invariant.  Nothing gates what the owner watches or learns.
"""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path
from typing import Any, Optional, Sequence

from ..core.lanes import INTERACTIVE, STANDARD
from ..core.logging_setup import get_logger
from .store import (
    learning_stats,
    metrics,
    parallel_map,
    record_outcome,
    resolve_workers,
    store_health,
)

__all__ = [
    "DEPARTMENT",
    "SPECIALISTS",
    "main",
    "qa_self_check",
    "refresh_all",
    "self_proof",
    "sources_health",
]

DEPARTMENT = "sources"
_log = get_logger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "software": {"module": "nomorals.sources.software",
                 "responsibility": "software catalogue + alternatives "
                                   "graph, live AlternativeTo merge"},
    "watchtower": {"module": "nomorals.sources.watchtower",
                   "responsibility": "outward outage watch: probes, "
                                     "baselines, verdicts, incidents"},
    "learning": {"module": "nomorals.sources.learning",
                 "responsibility": "free-learning collection, health "
                                   "probes, live search rungs"},
    "store": {"module": "nomorals.sources.store",
              "responsibility": "durable atomic stores, quarantine "
                                "recovery, lanes, metrics, learning"},
    "corporation": {"module": "nomorals.sources.department",
                    "responsibility": "registry, health, parallel "
                                      "refresh, QA, standalone proof"},
}


def sources_health(home: Any = None) -> dict[str, Any]:
    """Department health across every specialist store (no probing)."""
    from .learning import LearningCollection
    from .software import SoftwareCatalog
    from .watchtower import WatchtowerStore, _resolve_home

    home_path = _resolve_home(home, None)
    specialists: dict[str, Any] = {}
    degraded = False
    for name, build in (
            ("watchtower", lambda: WatchtowerStore(home_path).health()),
            ("learning", lambda: LearningCollection(home_path).health()),
            ("software", lambda: SoftwareCatalog(home_path).health())):
        try:
            specialists[name] = build()
            degraded = degraded or specialists[name].get(
                "status") == "degraded"
        except Exception as exc:  # noqa: BLE001 — report, never crash
            specialists[name] = {"status": "error",
                                 "error": f"{type(exc).__name__}: {exc}"}
            degraded = True
            record_outcome("health", False,
                           detail=f"{name}: {exc}", status="errored")
    return {"department": DEPARTMENT,
            "status": "degraded" if degraded else "ok",
            "specialists": SPECIALISTS, "stores": specialists,
            "recovery": store_health(), "metrics": metrics(),
            "learning": learning_stats(),
            "lanes": {"workers": resolve_workers(),
                      "owner_lane": "reserved interactive",
                      "ordering": "per-target/per-entry/per-rung FIFO",
                      "aging": True, "backpressure": True}}


def refresh_all(home: Any = None, *, fetcher: Any = None,
                connector: Any = None, learning_fetcher: Any = None,
                workers: int | None = None,
                owner: bool = False) -> dict[str, Any]:
    """Refresh every specialist in parallel; failure-isolated.

    Watchtower tick, learning-health refresh and catalogue census
    are independent departments: they run concurrently on lanes
    (owner-interactive when ``owner``), one failing never sinks
    the others, and each teaches success/failure under its label.
    """
    from .learning import LearningCollection, refresh_health
    from .software import SoftwareCatalog
    from .watchtower import _resolve_home, run_watchtower_tick_once

    home_path = _resolve_home(home, None)

    def _watchtower() -> dict[str, Any]:
        return run_watchtower_tick_once(
            home=home_path, fetcher=fetcher, connector=connector,
            workers=workers)

    def _learning() -> dict[str, Any]:
        collection = LearningCollection(home_path)
        return refresh_health(collection, fetcher=learning_fetcher,
                              workers=workers)

    def _software() -> dict[str, Any]:
        return SoftwareCatalog(home_path).health()

    jobs = [("watchtower", _watchtower), ("learning", _learning),
            ("software", _software)]
    outcomes = parallel_map(
        lambda job: job[1](), jobs, key=lambda job: f"dept:{job[0]}",
        priority=INTERACTIVE if owner else STANDARD, workers=workers,
        action="refresh_all_specialist")
    result: dict[str, Any] = {
        name: (outcome["value"] if outcome["ok"]
               else {"ok": False, "error": outcome["error"]})
        for (name, _fn), outcome in zip(jobs, outcomes)}
    result["ok"] = all(o["ok"] for o in outcomes)
    record_outcome("refresh_all", bool(result["ok"]),
                   detail=", ".join(name for name, _ in jobs))
    return result


def qa_self_check() -> dict[str, Any]:
    """Standalone QA on isolated stores with injected fetchers.

    No network, no credentials: parallel tick, parallel health
    refresh, corrupt-store quarantine, batch catalogue merge,
    health surface.  Every check's verdict returned.
    """
    from .learning import LearningCollection, _ProbeResult, refresh_health
    from .software import SoftwareCatalog, SoftwareRecord
    from .watchtower import (
        WatchTarget,
        WatchtowerStore,
        run_watchtower_tick_once,
    )

    checks: dict[str, bool] = {}
    detail: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="nm-sources-") as tmp:
        home = Path(tmp)
        store = WatchtowerStore(home)
        for i in range(12):
            store.add_target(WatchTarget(
                name=f"svc-{i}", url=f"https://svc-{i}.example",
                critical=(i == 0)))

        def slow_fetch(url: str, timeout: float):
            time.sleep(0.1)
            return 200, b"<html>ok</html>", 5.0

        started = time.perf_counter()
        tick = run_watchtower_tick_once(home=home, fetcher=slow_fetch,
                                        workers=12)
        detail["tick_s"] = round(time.perf_counter() - started, 3)
        checks["tick_checked_all"] = tick["checked"] == 12
        # Serial would be 1.2 s of sleep alone; lanes overlap it.
        checks["tick_parallel"] = detail["tick_s"] < 0.8

        collection = LearningCollection(home)
        body = b" ".join(
            f'<a href="https://example.org/{i}">x</a>'.encode()
            for i in range(5))
        refreshed = refresh_health(
            collection,
            fetcher=lambda url: _ProbeResult(200, body, {}))
        checks["refresh_checked"] = refreshed["checked"] > 0
        checks["refresh_live"] = refreshed["live"] == refreshed["checked"]

        catalog = SoftwareCatalog(home)
        catalog.upsert_many([
            SoftwareRecord(name=f"App {i}", slug=f"app-{i}")
            for i in range(20)])
        checks["catalog_batch"] = catalog.health()["records"] >= 20

        # Corrupt a store: quarantine preserves it, health reports.
        (home / "data" / "watchtower.json").write_text(
            "{not json", encoding="utf-8")
        recovered = WatchtowerStore(home)
        checks["corrupt_quarantined"] = bool(
            recovered.recovery.get("quarantined"))
        checks["quarantine_preserved"] = bool(
            recovered.recovery.get("quarantined")
            and Path(recovered.recovery["quarantined"]).exists())

        health = sources_health(home)
        checks["health_surface"] = health["department"] == "sources" \
            and set(health["stores"]) == {"watchtower", "learning",
                                          "software"}
    ok = all(checks.values())
    record_outcome("standalone_proof", ok,
                   detail=json.dumps(checks, sort_keys=True))
    if not ok:
        record_outcome("standalone_proof", False,
                       detail="qa checks failed", status="errored")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks,
            "detail": detail, "metrics": metrics()}


def self_proof() -> int:
    """Run QA and print the verdict; 0 only when every check passes."""
    result = qa_self_check()
    print(json.dumps(result, indent=2, default=str))
    return 0 if result["ok"] else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Standalone CLI: health / doctor / demo / self-test / json."""
    parser = argparse.ArgumentParser(
        prog="nomorals.sources.department",
        description="Sources department: health, doctor, standalone proof")
    parser.add_argument("command", nargs="?", default="self-test",
                        choices=("health", "doctor", "demo",
                                 "self-test", "json"))
    parser.add_argument("--home", default=None,
                        help="store home (default: resolved NM home)")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command in ("health", "json"):
        print(json.dumps(sources_health(args.home), indent=2,
                         default=str))
        return 0
    return self_proof()


if __name__ == "__main__":
    raise SystemExit(main())
