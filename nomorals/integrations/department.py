"""The integrations department as a complete corporation.

The specialists already cover the domain's core — email, calendar,
shopping/Naija, smart home (+ native WeMo/Z-Wave home backends),
MQTT, digital twin, routines, market data, payments, voice/STT and
the sentinel bridge, assembled by the ``expose`` construction facade.
This organ is the corporation around them, composed into the one
system, never a parallel truth:

- **Specialists registry** — every sub-department, module and
  responsibility declared in one place (:data:`SPECIALISTS`).
- **Catalog** — specialists plus the honest backend descriptors from
  ``expose`` (advertised-but-unimplemented backends are never
  reported available).
- **Health / doctor** — specialist import probe in parallel on
  lanes; import-only, no network, no credentials, no device
  commands, no money movement.
- **Pipeline** — :func:`dispatch_batch`: many integration calls in
  parallel on priority lanes (per-key FIFO so one account/device
  keeps its order, reserved owner lane, aging, backpressure, error
  isolation, input-order results).  Profile-aware width, owner
  override unlimited; capability never shrinks with the profile.
- **State** — :class:`IntegrationsLedger`: atomic schema-versioned
  metrics snapshot, v0->v1 migration, corrupt quarantine + rebuild.
- **Learning** — every outcome, success AND failure, into the shared
  department-learning contract under its true label (errored/stale =
  failure, denied = access-path, permission never success);
  :func:`learning_stats` consumes stats + evolution targets.
- **QA / standalone proof** — :func:`qa_self_check`,
  :func:`self_proof`, ``python -m nomorals.integrations
  demo|doctor|health|json`` with fake integrations only: parallel
  batch speed/order/key-FIFO/owner lane, honest backend catalog,
  MQTT topic grammar + condition wait, calendar cursor home under
  NM_HOME, ledger recovery.  No network, no credentials, no real
  traffic.
- **Tool** — :data:`TOOL_SPEC` + :func:`register_tool` (coordinator
  wires the shared registry; this module does not edit it).

Owner sovereignty: the owner rides the interactive lane,
``NM_INTEGRATIONS_WORKERS`` / ``workers=`` overrides width without
limit (0 = sized to the work).  Control mechanisms (per-device
gates, payment approval) are for sovereignty/reliability, never
moral gatekeeping.  Truly free.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import importlib
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Optional, Sequence

__all__ = [
    "DEPARTMENT", "SCHEMA", "SPECIALISTS", "STUDIO", "TOOL_SPEC",
    "IntegrationsLedger", "backends", "catalog", "dispatch_batch",
    "doctor", "integrations_health", "learning_stats", "main",
    "metrics", "qa_self_check", "record_outcome", "register_tool",
    "resolve_workers", "self_proof", "suppress_learning",
]

DEPARTMENT = "integrations"
SCHEMA = "nomorals.integrations.department/v1"
_log = logging.getLogger(__name__)

SPECIALISTS: dict[str, dict[str, str]] = {
    "email": {"module": "nomorals.integrations.email_integration",
        "responsibility": "Gmail API + IMAP/SMTP email, digest "
                          "formatting, honest backend detection"},
    "calendar": {"module": "nomorals.integrations.calendar_integration",
        "responsibility": "Google Calendar events, free-time, "
                          "incremental sync cursors under NM_HOME"},
    "shopping": {"module": "nomorals.integrations.shopping_integration",
        "responsibility": "product search and price comparison"},
    "naija_deals": {"module": "nomorals.integrations.naija_deals",
        "responsibility": "Naija deal hunting, price alerts/history"},
    "naija_shopping": {"module": "nomorals.integrations.naija_shopping",
        "responsibility": "Naija marketplace engine, steal scoring, "
                          "watchlist, FX"},
    "smarthome": {"module": "nomorals.integrations.smarthome_integration",
        "responsibility": "Home Assistant + native backends, devices, "
                          "scenes, per-device control gate"},
    "home": {"module": "nomorals.integrations.home",
        "responsibility": "native WeMo/Z-Wave backends under one "
                          "contract, subscriptions, emulators"},
    "mqtt": {"module": "nomorals.integrations.mqtt_client",
        "responsibility": "MQTT/Zigbee2MQTT bridge, reconnect "
                          "supervision, state cache, triggers"},
    "digital_twin": {"module": "nomorals.integrations.digital_twin",
        "responsibility": "persistent queryable home model, "
                          "anomalies, rhythms, what-changed"},
    "routines": {"module": "nomorals.integrations.routines",
        "responsibility": "natural-language routines -> validated "
                          "HA automations, confirm-before-activate"},
    "market_data": {"module": "nomorals.integrations.market_data",
        "responsibility": "keyless-first quotes/OHLCV, provider "
                          "health/circuit breaker, parallel batch"},
    "payments": {"module": "nomorals.integrations.payment_integration",
        "responsibility": "wallets, virtual cards, transactions, "
                          "approval flow"},
    "voice": {"module": "nomorals.integrations.voice_integration",
        "responsibility": "TTS/STT engines, voice messages/commands"},
    "stt": {"module": "nomorals.integrations.stt",
        "responsibility": "speech-to-text with word/segment timing"},
    "sentinel_bridge": {"module": "nomorals.integrations.sentinel_bridge",
        "responsibility": "backtest, paper trading, risk guards, "
                          "strategy registry"},
    "expose": {"module": "nomorals.integrations.expose",
        "responsibility": "construction facade + honest backend "
                          "descriptors for every specialist"},
    "pipeline": {"module": "nomorals.integrations.department",
        "responsibility": "dispatch_batch on priority lanes: per-key "
                          "FIFO, owner lane, backpressure, isolation"},
    "state": {"module": "nomorals.integrations.department",
        "responsibility": "IntegrationsLedger snapshot, schema + "
                          "migration, atomic write, quarantine"},
    "metrics": {"module": "nomorals.integrations.department",
        "responsibility": "per-action counters/latency, health + "
                          "doctor surfaces"},
    "learning": {"module": "nomorals.core.department_learning",
        "responsibility": "shared record_outcome contract, success "
                          "AND failure, true labels, targets"},
    "tool": {"module": "nomorals.integrations.department",
        "responsibility": "brain tool surface (TOOL_SPEC + "
                          "register_tool hook)"},
    "corporation": {"module": "nomorals.integrations.department",
        "responsibility": "lanes, metrics, health, learning, QA, "
                          "standalone proof"},
}

STUDIO = {
    "name": "integrations department studio",
    "operation": "every external service the system touches, "
                 "honestly described, parallel, learning from "
                 "every call",
    "departments": tuple(
        {"name": name, "stage": i + 1,
         "responsibility": spec["responsibility"],
         "quality_bar": "complete in its domain, standalone-provable, "
                        "composed into the one system"}
        for i, (name, spec) in enumerate(SPECIALISTS.items())),
}

TOOL_SPEC = {
    "name": "integrations_department",
    "description": "Integrations department corporation: specialist "
                   "catalog + honest backend descriptors, health/"
                   "doctor, per-action metrics, department learning "
                   "(success AND failure, true labels), and parallel "
                   "batch dispatch on priority lanes.",
    "actions": ("status", "health", "doctor", "catalog", "backends",
                "metrics", "learning", "qa", "batch"),
    "capability": "db.read",
}

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "integrations_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count(action: str, success: bool, latency_ms: float | None,
           detail: str = "") -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if not success and detail:
            row["last_error"] = detail[:200]
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one integration outcome: metrics + shared learning.

    True labels: denied = access-path, stale/errored = failure,
    permission never success.  Fail-open, never blocks the call."""
    _count(action, success, latency_ms, detail)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001
        _log.debug("integrations learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    with _lock:
        actions = {name: dict(row) for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    shared: dict[str, Any] = {}
    targets: list[dict[str, Any]] = []
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)

        shared = department_learning_stats(DEPARTMENT)
        targets = evolution_targets(department=DEPARTMENT)
    except Exception as exc:  # noqa: BLE001 - honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


def backends() -> dict[str, Any]:
    """Honest backend descriptors via the expose facade."""
    try:
        from . import expose

        return {
            "email": expose.describe_email_backends(),
            "calendar": expose.describe_calendar_backends(),
            "smart_home": expose.describe_smart_home_backends(),
        }
    except Exception as exc:  # noqa: BLE001 - honest absence
        return {"error": f"{type(exc).__name__}: {exc}"}


def catalog() -> dict[str, Any]:
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "specialists": SPECIALISTS,
            "specialist_count": len(SPECIALISTS),
            "backends": backends(),
            "studio": STUDIO["name"]}


def integrations_health() -> dict[str, Any]:
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": True,
            "specialists": sorted(SPECIALISTS), "metrics": metrics()}


def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width: explicit > NM_INTEGRATIONS_WORKERS > tune > CPU.

    0/negative from the owner = unlimited, sized to the work.
    Capability never shrinks with the profile; only width adapts."""
    chosen = workers
    if chosen is None:
        raw = os.environ.get("NM_INTEGRATIONS_WORKERS", "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        try:
            from ..core.lanes import default_workers

            chosen = default_workers()
        except Exception:  # noqa: BLE001
            chosen = os.cpu_count() or 4
    if chosen <= 0:
        return max(1, items or 1)
    return max(1, min(chosen, items) if items else chosen)


def dispatch_batch(items: Sequence[dict[str, Any]], *,
                   workers: int | None = None,
                   owner: bool = False) -> dict[str, Any]:
    """Run integration calls in parallel; results in input order.

    Each item: ``{name, fn, args?, kwargs?, key?, priority?}``.
    Same ``key`` (one account/device) = FIFO, different keys
    parallel, owner items ride the reserved interactive lane.
    One bad call is isolated and learned as errored; the batch
    learns success only when every call succeeded."""
    started = time.monotonic()
    jobs = list(items or [])
    if not jobs:
        return {"ok": True, "results": [], "count": 0, "elapsed_ms": 0.0}
    width = resolve_workers(workers, items=len(jobs))

    def _one(index: int, job: dict[str, Any]) -> dict[str, Any]:
        name = str(job.get("name") or f"job-{index}")
        t0 = time.monotonic()
        try:
            value = job["fn"](*(job.get("args") or ()),
                              **(job.get("kwargs") or {}))
            record_outcome(f"batch:{name}", True,
                           latency_ms=(time.monotonic() - t0) * 1000)
            return {"index": index, "name": name, "ok": True,
                    "result": value}
        except Exception as exc:  # noqa: BLE001 - isolate, report
            record_outcome(f"batch:{name}", False, status="errored",
                           detail=f"{type(exc).__name__}: {exc}"[:200],
                           latency_ms=(time.monotonic() - t0) * 1000)
            return {"index": index, "name": name, "ok": False,
                    "error": f"{type(exc).__name__}: {exc}"[:300]}

    results: list[dict[str, Any] | None] = [None] * len(jobs)
    try:
        from ..core.lanes import (INTERACTIVE, STANDARD,
                                  PriorityLaneExecutor)

        lanes = PriorityLaneExecutor(
            workers=width, thread_name_prefix="integrations-batch", work_kind="unknown")
        try:
            futures = []
            for i, job in enumerate(jobs):
                prio = job.get("priority")
                if prio is None:
                    prio = INTERACTIVE if (owner or job.get("owner")) \
                        else STANDARD
                futures.append(lanes.submit(
                    _one, i, job, priority=int(prio),
                    key=str(job["key"]) if job.get("key") else None))
            for i, future in enumerate(futures):
                results[i] = future.result()
        finally:
            lanes.shutdown(wait=True)
    except Exception:  # noqa: BLE001 - lanes unavailable: still parallel
        from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

        with ThreadPoolExecutor(
                max_workers=width,
                thread_name_prefix="integrations-batch", work_kind="unknown") as pool:
            futures = [pool.submit(_one, i, job)
                       for i, job in enumerate(jobs)]
            for i, future in enumerate(futures):
                results[i] = future.result()
    elapsed = (time.monotonic() - started) * 1000
    failures = sum(1 for r in results if r and not r["ok"])
    record_outcome("dispatch_batch", failures == 0,
                   detail=f"{len(jobs)} jobs, {failures} failed, "
                          f"width={width}", latency_ms=elapsed)
    return {"ok": failures == 0, "results": results,
            "count": len(jobs), "failures": failures,
            "workers": width, "elapsed_ms": round(elapsed, 3)}


def doctor() -> dict[str, Any]:
    """Probe every specialist module import in parallel.

    Import-only: no network, credentials, device commands or money."""
    modules = sorted({spec["module"] for spec in SPECIALISTS.values()
                      if spec["module"].startswith(
                          "nomorals.integrations")})

    def probe(module: str) -> dict[str, Any]:
        try:
            importlib.import_module(module)
            return {"module": module, "ok": True}
        except Exception as exc:  # noqa: BLE001 - report, never hide
            return {"module": module, "ok": False,
                    "error": f"{type(exc).__name__}: {exc}"[:300]}

    batch = dispatch_batch(
        [{"name": m, "fn": probe, "args": (m,)} for m in modules])
    probes = [r["result"] for r in batch["results"] if r and r["ok"]]
    ok = all(p["ok"] for p in probes) and len(probes) == len(modules)
    record_outcome("doctor", ok,
                   detail=f"{sum(p['ok'] for p in probes)}/{len(modules)}"
                          " specialists importable")
    return {"department": DEPARTMENT, "ok": ok, "probes": probes,
            "backends": backends(), "learning": learning_stats()}


class IntegrationsLedger:
    """Durable metrics snapshot: atomic JSON, schema, migration,
    corrupt quarantine + rebuild."""

    def __init__(self, home: str | Path | None = None) -> None:
        base = Path(home).expanduser() if home is not None else Path(
            (os.environ.get("NM_HOME") or "").strip()
            or "~/.nomorals").expanduser()
        self.dir = base / "integrations_department"
        self.path = self.dir / "ledger.json"

    def save(self, snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = {"schema": SCHEMA, "version": 1,
                   "saved_at": time.time(),
                   "metrics": snapshot if snapshot is not None
                   else metrics()}
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".ledger.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        tmp.replace(self.path)
        record_outcome("ledger_save", True)
        return payload

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"schema": SCHEMA, "version": 1, "metrics": {},
                    "recovered": "absent"}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - quarantine + rebuild
            quarantine = self.path.with_name(
                f"ledger.corrupt.{int(time.time())}.json")
            try:
                self.path.replace(quarantine)
            except OSError:
                quarantine = self.path
            record_outcome("ledger_recovery", False, status="errored",
                           detail=f"corrupt ledger quarantined: {exc}")
            return {"schema": SCHEMA, "version": 1, "metrics": {},
                    "recovered": "quarantined",
                    "quarantine": str(quarantine)}
        if isinstance(data, dict) and "version" not in data:
            return {"schema": SCHEMA, "version": 1, "metrics": data,
                    "recovered": "migrated-v0"}
        return data if isinstance(data, dict) else {
            "schema": SCHEMA, "version": 1, "metrics": {},
            "recovered": "invalid"}


def qa_self_check() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("specialists-complete",
          {"email", "calendar", "smarthome", "home", "mqtt",
           "market_data", "payments", "voice", "expose", "pipeline",
           "state", "metrics", "learning", "tool"} <= set(SPECIALISTS),
          f"{len(SPECIALISTS)} sub-departments declared")
    cat = backends()
    advertised = [b for group in cat.values() if isinstance(group, list)
                  for b in group]
    check("backends-honest",
          bool(advertised)
          and all(b.get("available") is True for b in advertised),
          "no unimplemented backend advertised as available")
    check("workers-owner-unlimited",
          resolve_workers(0, items=7) == 7
          and resolve_workers(3, items=7) == 3,
          "0 = sized to work, explicit pins")
    with suppress_learning():
        out = dispatch_batch([
            {"name": "a", "fn": lambda: 1},
            {"name": "boom", "fn": lambda: (_ for _ in ()).throw(
                ValueError("x"))},
            {"name": "c", "fn": lambda: 3}])
    check("batch-isolation-order",
          [r["name"] for r in out["results"]] == ["a", "boom", "c"]
          and out["failures"] == 1 and not out["ok"],
          "one bad call isolated, order kept")
    ok = all(c["ok"] for c in checks)
    record_outcome("qa_self_check", ok,
                   detail=f"{sum(c['ok'] for c in checks)}/{len(checks)}")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof with fake integrations only."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    order: list[str] = []
    order_lock = threading.Lock()

    def keyed(tag: str) -> str:
        with order_lock:
            order.append(tag)
        time.sleep(0.05)
        return tag

    def slow() -> str:
        time.sleep(0.25)
        return "slow"

    t0 = time.monotonic()
    out = dispatch_batch(
        [{"name": f"bg{i}", "fn": slow, "key": f"acct{i}",
          "priority": 20} for i in range(8)]
        + [{"name": "same-acct-1", "fn": keyed, "args": ("first",),
            "key": "acct:same"},
           {"name": "same-acct-2", "fn": keyed, "args": ("second",),
            "key": "acct:same"},
           {"name": "owner", "fn": lambda: "now", "owner": True}],
        workers=8)
    elapsed = time.monotonic() - t0
    check("parallel-batch", out["ok"] and elapsed < 1.4,
          f"11 jobs (8x0.25s) in {elapsed:.2f}s at width 8 (serial 2.0s+)")
    check("per-key-fifo", order == ["first", "second"],
          f"same-account order {order}")
    check("owner-lane", out["results"][-1]["result"] == "now",
          "owner job completed in saturated batch")

    from .mqtt_client import MQTTBridge

    bridge = MQTTBridge(host="127.0.0.1", client_factory=lambda: None)
    check("mqtt-topic-grammar",
          bridge._topic_matches("zigbee2mqtt/+/state",
                                "zigbee2mqtt/lamp/state")
          and bridge._topic_matches("zigbee2mqtt/#",
                                    "zigbee2mqtt/lamp/state")
          and not bridge._topic_matches("a/#/b", "a/x/b"),
          "+ one level, # last only")
    bridge._handle_message("zigbee2mqtt/lamp",
                           b'{"state": "ON", "brightness": 80}')
    state = bridge.device_state("lamp") or {}
    state["state"] = "HACKED"
    check("mqtt-state-copy-and-wait",
          bridge.wait_for_state("lamp", "ON", timeout=1)
          and (bridge.device_state("lamp") or {})["state"] == "ON",
          "condition wait instant; cache copy cannot corrupt truth")

    with tempfile.TemporaryDirectory(prefix="integrations-proof-") as tmp:
        old_home = os.environ.get("NM_HOME")
        os.environ["NM_HOME"] = tmp
        try:
            from . import calendar_integration as cal

            check("calendar-cursor-home",
                  cal._sync_db_path().startswith(tmp),
                  cal._sync_db_path())
        finally:
            if old_home is None:
                os.environ.pop("NM_HOME", None)
            else:
                os.environ["NM_HOME"] = old_home
        ledger = IntegrationsLedger(Path(tmp))
        ledger.save({"calls": 5})
        check("ledger-roundtrip",
              ledger.load()["metrics"] == {"calls": 5}, "atomic save")
        ledger.path.write_text("{corrupt", encoding="utf-8")
        check("ledger-quarantine",
              ledger.load().get("recovered") == "quarantined",
              "corrupt snapshot quarantined + rebuilt")

    qa = qa_self_check()
    check("qa-self-check", qa["ok"], f"{len(qa['checks'])} checks")
    ok = all(c["ok"] for c in checks)
    record_outcome("standalone_proof", ok,
                   detail=f"{sum(c['ok'] for c in checks)}/{len(checks)}")
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": ok,
            "checks": checks, "catalog": catalog()}


def register_tool(registry: Any) -> Any:
    """Register ``integrations_department`` if handed a registry."""
    def integrations_department(action: str = "status",
                                actions: list[str] | None = None,
                                workers: int | None = None,
                                **kwargs: Any) -> dict[str, Any]:
        if action in ("status", "health"):
            return {"ok": True, **integrations_health()}
        if action == "doctor":
            return doctor()
        if action == "catalog":
            return {"ok": True, **catalog()}
        if action == "backends":
            return {"ok": True, "backends": backends()}
        if action == "metrics":
            return {"ok": True, "metrics": metrics()}
        if action == "learning":
            return {"ok": True, **learning_stats()}
        if action == "qa":
            qa = qa_self_check()
            return {"ok": qa["ok"], "qa": qa}
        if action == "batch":
            names = actions or ["catalog", "backends", "metrics"]
            fns = {"catalog": catalog, "backends": backends,
                   "metrics": metrics, "health": integrations_health,
                   "learning": learning_stats}
            unknown = [n for n in names if n not in fns]
            if unknown:
                return {"ok": False,
                        "error": f"unknown batch actions {unknown}",
                        "actions": sorted(fns)}
            return dispatch_batch(
                [{"name": n, "key": f"action:{n}", "fn": fns[n]}
                 for n in names], workers=workers, owner=True)
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": list(TOOL_SPEC["actions"])}

    register = getattr(registry, "register", None)
    if register is None:
        raise TypeError("registry has no register()")
    try:
        decorator = register(TOOL_SPEC["name"],
                             description=TOOL_SPEC["description"],
                             capability=TOOL_SPEC["capability"])
    except TypeError:
        decorator = register(TOOL_SPEC["name"])
    if callable(decorator):
        return decorator(integrations_department)
    return integrations_department


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Integrations department: demo|doctor|health|json")
    parser.add_argument("command", nargs="?", default="demo",
                        choices=("demo", "doctor", "health", "json"))
    args = parser.parse_args(argv)
    if args.command == "doctor":
        result: dict[str, Any] = doctor()
    elif args.command == "health":
        result = integrations_health()
    elif args.command == "json":
        result = {"catalog": catalog(), "metrics": metrics(),
                  "learning": learning_stats()}
    else:
        result = self_proof()
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
