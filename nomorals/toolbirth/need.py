"""Tool-birth need ledger: dedupe, ranking, crash-safe store.

A need is a capability Devon does not have yet, with evidence. The
same need is never birthed twice in parallel: records dedupe on
(tenant, normalized capability) and merge evidence instead. Needs are
ranked, never queued serially behind each other; owner-lane needs
rank first and background births never queue ahead of the owner.

The ledger is one JSON file under ``<home>/toolbirth/ledger.json``.
Reads on an absent ledger create nothing. A corrupt ledger is named
unavailable and never silently emptied; a symlinked store is
refused. Writes are atomic (tmp + fsync + replace). Tenant scoping
is fail-closed: every record is stamped with its tenant and owner,
and cross-tenant lookups answer not-found, never leak.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

LEDGER_VERSION = 1
LANES = ("owner", "interactive", "background")
NEED_STATUSES = ("open", "birthing", "resolved", "dropped")
_SECRET_KEYS = {"token", "password", "secret", "api_key", "authorization",
                "credential", "private_key"}


class LedgerError(Exception):
    """Named ledger failure; ``kind`` maps to the query error_kind."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def normalize_capability(capability: str) -> str:
    return re.sub(r"\s+", " ", capability.strip().lower())


def dedupe_key(tenant_id: str, capability: str) -> str:
    raw = f"{tenant_id}\x00{normalize_capability(capability)}"
    return hashlib.sha256(raw.encode()).hexdigest()


def need_id_for(tenant_id: str, capability: str) -> str:
    return "need-" + dedupe_key(tenant_id, capability)[:16]


def rank_score(need: dict[str, Any], *, now: float | None = None) -> float:
    """Ranking, not a serial queue: lane, priority, evidence, age.

    Aging means a background need is delayed under load, never
    starved forever; the owner lane always outranks background.
    """
    lane_weight = {"owner": 1000.0, "interactive": 500.0,
                   "background": 0.0}.get(str(need.get("lane")), 0.0)
    priority = float(need.get("priority") or 0)
    evidence = len(need.get("evidence") or [])
    created = float(need.get("created_at") or 0)
    age_hours = max(0.0, ((now or time.time()) - created) / 3600.0)
    return lane_weight + priority * 10.0 + evidence * 5.0 + min(age_hours, 100.0)


def ranked(needs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    now = time.time()
    ordered = sorted(needs, key=lambda n: (-rank_score(n, now=now),
                                           float(n.get("created_at") or 0)))
    out = []
    for index, need in enumerate(ordered, 1):
        out.append({**need, "rank": index,
                    "score": round(rank_score(need, now=now), 3)})
    return out


def empty_ledger() -> dict[str, Any]:
    return {"version": LEDGER_VERSION, "needs": [], "specs": [],
            "receipts": [], "candidates": [], "deployments": []}


def ledger_path(home: Path) -> Path:
    return home / "toolbirth" / "ledger.json"


def check_store(home: Path) -> Path:
    """Refuse symlinks anywhere on the store path; return the file."""
    path = ledger_path(home)
    for candidate in (home, path.parent, path):
        if candidate.is_symlink():
            raise LedgerError("refused",
                              "toolbirth ledger must not be a symlink")
    return path


def load_ledger(home: Path) -> dict[str, Any]:
    """Read the ledger; absent reads empty and creates nothing."""
    path = check_store(home)
    if not path.exists():
        return empty_ledger()
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        raise LedgerError("unavailable",
                          "toolbirth ledger is unreadable") from None
    try:
        data = json.loads(raw)
    except ValueError:
        raise LedgerError(
            "unavailable",
            "toolbirth ledger is damaged; refusing to empty it") from None
    if (not isinstance(data, dict)
            or data.get("version") != LEDGER_VERSION
            or not all(isinstance(data.get(k), list)
                       for k in ("needs", "specs", "receipts"))):
        raise LedgerError(
            "unavailable",
            "toolbirth ledger is damaged; refusing to empty it")
    for key in ("candidates", "deployments"):
        if key in data and not isinstance(data[key], list):
            raise LedgerError(
                "unavailable",
                "toolbirth ledger is damaged; refusing to empty it")
        data.setdefault(key, [])
    return data


def save_ledger(home: Path, data: dict[str, Any]) -> None:
    path = check_store(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink():
        raise LedgerError("refused",
                          "toolbirth ledger must not be a symlink")
    tmp = path.with_suffix(".json.tmp")
    if tmp.is_symlink():
        raise LedgerError("refused",
                          "toolbirth ledger must not be a symlink")
    payload = json.dumps(data, indent=1, sort_keys=True)
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def record_need(data: dict[str, Any], *, tenant_id: str, owner_id: str,
                capability: str, source: str, lane: str,
                priority: float, evidence: list[str]) -> tuple[dict, bool]:
    """Insert or dedupe-merge a need. Returns (need, created)."""
    key = dedupe_key(tenant_id, capability)
    now = time.time()
    for need in data["needs"]:
        if (need.get("dedupe_key") == key
                and need.get("status") in ("open", "birthing")):
            merged = list(need.get("evidence") or [])
            for item in evidence:
                if item not in merged:
                    merged.append(item)
            need["evidence"] = merged
            need["priority"] = max(float(need.get("priority") or 0),
                                   float(priority))
            if lane == "owner":
                need["lane"] = "owner"
            need["seen_count"] = int(need.get("seen_count") or 1) + 1
            need["updated_at"] = now
            return need, False
    need = {
        "need_id": need_id_for(tenant_id, capability),
        "dedupe_key": key,
        "tenant_id": tenant_id,
        "owner_id": owner_id,
        "capability": capability.strip(),
        "source": source,
        "lane": lane,
        "priority": float(priority),
        "evidence": list(evidence),
        "status": "open",
        "seen_count": 1,
        "created_at": now,
        "updated_at": now,
    }
    data["needs"].append(need)
    return need, True


def find_need(data: dict[str, Any], *, tenant_id: str,
              need_id: str) -> dict[str, Any] | None:
    """Tenant-scoped lookup; cross-tenant is indistinguishable from absent."""
    for need in data["needs"]:
        if need.get("need_id") == need_id \
                and need.get("tenant_id") == tenant_id:
            return need
    return None


def scrub_details(details: dict[str, Any]) -> str | None:
    """Name a secret-bearing key; secrets never enter receipts."""
    for key in details:
        if str(key).strip().lower() in _SECRET_KEYS:
            return f"details must not carry {str(key).strip().lower()}"
    return None


__all__ = ["LANES", "LEDGER_VERSION", "NEED_STATUSES", "LedgerError",
           "check_store", "dedupe_key", "empty_ledger", "find_need",
           "ledger_path", "load_ledger", "need_id_for",
           "normalize_capability", "rank_score", "ranked", "record_need",
           "save_ledger", "scrub_details"]
