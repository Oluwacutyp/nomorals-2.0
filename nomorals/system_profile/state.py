"""Durable state for the system_profile department.

The department was state-thin: metrics, change history and snapshot
knowledge lived only in process memory, so every restart forgot what
the machine looked like, what changed, and how the probes had been
performing. This organ is the durable ledger:

- **Schema-versioned JSON** under
  ``$NM_HOME/system_profile/department_state.json``
  (``NM_SYSPROFILE_DEPT_STATE`` relocates it), atomic write
  (unique tmp + fsync + rename), corrupt-file quarantine + recovery
  (never silently read as empty, never deleted), migration from the
  pre-schema shape.
- **Per-action metrics + audit trail** persisted across restarts;
  the department seeds its session counters from here.
- **Snapshot history** — privacy-minimal profile summaries (kind,
  tuning, cloud, CPU model, memory total, gap count, changed keys;
  never public IP, hostname, serials or interface addresses) so
  "what changed since yesterday / last boot" survives restarts.
  Retention is owner-controlled (``NM_SYSPROFILE_HISTORY_MAX``,
  ``0`` = unlimited; ``NM_SYSPROFILE_AUDIT_MAX`` likewise).

State is observability, never a parallel profile truth: detection
still comes from ``core.profile`` via ``profile.py``; this ledger
only remembers outcomes and summaries. Fail-open everywhere —
state damage must never break profiling. Owner sovereignty: the
owner can relocate, bound, or delete the ledger at any time;
nothing here gates detection or filters what may be recorded.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

__all__ = [
    "SCHEMA",
    "audit_trail",
    "ledger_metrics",
    "record_action",
    "record_snapshot",
    "snapshot_history",
    "state_info",
    "state_path",
]

SCHEMA = "nomorals.system_profile.department/v1"
_log = logging.getLogger(__name__)

_lock = threading.Lock()
_cache: dict[str, Any] = {"path": None, "state": None}


def state_path() -> Path:
    """Ledger location: env override > ``$NM_HOME/system_profile/``."""
    raw = (os.environ.get("NM_SYSPROFILE_DEPT_STATE") or "").strip()
    if raw:
        return Path(os.path.expanduser(raw))
    home = (os.environ.get("NM_HOME") or "").strip() or "~/.nomorals"
    return (Path(os.path.expanduser(home)) / "system_profile"
            / "department_state.json")


def _fresh_state() -> dict[str, Any]:
    """Empty schema-v1 ledger."""
    return {"schema": SCHEMA, "department": "system_profile",
            "created_at": time.time(), "actions": {}, "audit": [],
            "snapshots": [], "recoveries": 0}


def _migrate(raw: Any) -> dict[str, Any]:
    """Migrate any historic ledger shape to schema v1, losslessly."""
    state = _fresh_state()
    if isinstance(raw, dict):
        for key in ("actions",):
            if isinstance(raw.get(key), dict):
                state[key] = raw[key]
        for key in ("audit", "snapshots"):
            if isinstance(raw.get(key), list):
                state[key] = raw[key]
        state["recoveries"] = int(raw.get("recoveries") or 0)
        if raw.get("created_at"):
            state["created_at"] = raw["created_at"]
    return state


def _load_locked() -> dict[str, Any]:
    """Load (and cache) the ledger; quarantine + recover if corrupt."""
    path = state_path()
    if _cache["path"] == str(path) and _cache["state"]:
        return _cache["state"]
    state = _fresh_state()
    if path.is_file():
        try:
            state = _migrate(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            quarantine = path.with_name(
                f"{path.name}.corrupt-{int(time.time())}")
            try:
                path.rename(quarantine)
            except OSError:
                quarantine = path
            state = _fresh_state()
            state["recoveries"] = 1
            state["audit"].append({
                "ts": time.time(), "event": "ledger_recovery",
                "detail": f"corrupt ledger quarantined to "
                          f"{quarantine.name}: {exc}"})
            _log.warning("system_profile ledger recovered: %s", exc)
    _cache.update(path=str(path), state=state)
    return state


def _save_locked(state: dict[str, Any]) -> None:
    """Atomic ledger write; fail-open (state never breaks profiling)."""
    path = state_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(
            f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(state, indent=1, default=str),
                       encoding="utf-8")
        with open(tmp, "rb") as fh:
            os.fsync(fh.fileno())
        tmp.rename(path)
    except OSError as exc:
        _log.debug("system_profile ledger write failed: %s", exc)


def _cap(env_name: str, default: int) -> int:
    """Retention cap from env; ``0`` = unlimited (owner), bad = default."""
    raw = (os.environ.get(env_name) or "").strip()
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    return default


def record_action(action: str, success: bool, *,
                  detail: str = "",
                  latency_ms: float | None = None,
                  status: str | None = None) -> None:
    """Persist one action outcome (metrics + audit). Fail-open."""
    try:
        with _lock:
            state = _load_locked()
            row = state["actions"].setdefault(action, {
                "calls": 0, "success": 0, "failure": 0, "denied": 0,
                "pending": 0, "latency_ms_total": 0.0,
                "latency_ms_max": 0.0, "last_at": 0.0,
                "last_detail": ""})
            row["calls"] += 1
            if status in ("denied", "forbidden", "unauthorized",
                          "blocked"):
                row["denied"] += 1
            elif status in ("pending", "queued", "running"):
                row["pending"] += 1
            else:
                row["success" if success else "failure"] += 1
            if latency_ms is not None:
                row["latency_ms_total"] += float(latency_ms)
                row["latency_ms_max"] = max(row["latency_ms_max"],
                                            float(latency_ms))
            row["last_at"] = time.time()
            row["last_detail"] = str(detail or "")[:300]
            state["audit"].append({
                "ts": time.time(), "event": action,
                "success": bool(success),
                "status": status or ("success" if success
                                     else "failure"),
                "detail": str(detail or "")[:300]})
            cap = _cap("NM_SYSPROFILE_AUDIT_MAX", 1000)
            if cap and len(state["audit"]) > cap:
                del state["audit"][:len(state["audit"]) - cap]
            _save_locked(state)
    except Exception:  # noqa: BLE001 — fail-open by contract
        _log.debug("system_profile state record failed", exc_info=True)


def record_snapshot(summary: dict[str, Any]) -> None:
    """Persist one privacy-minimal profile summary. Fail-open.

    Callers pass only kind/tuning/cloud/cpu-model/memory/gaps/
    changed-keys shaped data; this organ additionally strips any
    network-identity keys a caller might include by mistake.
    """
    try:
        clean = {k: v for k, v in dict(summary).items()
                 if k not in ("public_ip", "hostname", "local_ips",
                              "interfaces", "resolvers", "serial",
                              "serials", "mac", "macs")}
        clean.setdefault("ts", time.time())
        with _lock:
            state = _load_locked()
            state["snapshots"].append(clean)
            cap = _cap("NM_SYSPROFILE_HISTORY_MAX", 0)
            if cap and len(state["snapshots"]) > cap:
                del state["snapshots"][:len(state["snapshots"]) - cap]
            _save_locked(state)
    except Exception:  # noqa: BLE001 — fail-open by contract
        _log.debug("system_profile snapshot record failed",
                   exc_info=True)


def ledger_metrics() -> dict[str, Any]:
    """Persisted per-action counters (the durable truth)."""
    with _lock:
        state = _load_locked()
        actions = {k: dict(v) for k, v in state["actions"].items()}
        recoveries = state.get("recoveries", 0)
    return {"actions": actions,
            "calls": sum(r.get("calls", 0) for r in actions.values()),
            "failures": sum(r.get("failure", 0)
                            for r in actions.values()),
            "ledger_recoveries": recoveries}


def audit_trail(limit: int = 50) -> list[dict[str, Any]]:
    """Most recent audit entries (newest last); ``limit=0`` = all."""
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or limit < 0:
        raise TypeError("limit must be an integer at least 0 "
                        "(0 = all)")
    with _lock:
        audit = list(_load_locked()["audit"])
    return audit[-limit:] if limit and limit > 0 else audit


def snapshot_history(limit: int = 50) -> list[dict[str, Any]]:
    """Persisted profile summaries, newest last; ``limit=0`` = all."""
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or limit < 0:
        raise TypeError("limit must be an integer at least 0 "
                        "(0 = all)")
    with _lock:
        snapshots = list(_load_locked()["snapshots"])
    return snapshots[-limit:] if limit and limit > 0 else snapshots


def state_info() -> dict[str, Any]:
    """Ledger observability: path, schema, counts, recoveries."""
    with _lock:
        state = _load_locked()
        return {"schema": SCHEMA, "path": str(state_path()),
                "exists": state_path().is_file(),
                "actions": len(state["actions"]),
                "audit_entries": len(state["audit"]),
                "snapshots": len(state["snapshots"]),
                "recoveries": state.get("recoveries", 0),
                "created_at": state.get("created_at")}
