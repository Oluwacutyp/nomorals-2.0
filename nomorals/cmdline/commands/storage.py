"""``nm storage`` — CLI mirror of the ``/storage`` chat command.

    nm storage status [--json]      unified dashboard (read-only)
    nm storage check [full]         integrity (+FK when full)
    nm storage vacuum               VACUUM + optimize, before/after
    nm storage optimize             PRAGMA optimize
    nm storage migrations           migration status (never migrates)
    nm storage backups              both backup systems, labelled
    nm storage prune [--dry-run]    retention housekeeping sweep

All verbs render the one core in ``nomorals.storage.health`` — the
same dict chat ``/storage`` and the ``storage_status`` brain tool use.
"""

from __future__ import annotations

__all__ = [
    "storage_verb",
    "_cmd_storage",
]

import argparse
import sys
from typing import Any

from ..emit import _emit


def _health(context: Any, *, full: bool = False) -> dict[str, Any]:
    from ...storage.health import storage_health

    return storage_health(context.db, context.settings, full=full)


def storage_verb(args: argparse.Namespace, context: Any, verb: str,
                 rest: list[str]) -> int:
    """Shared verb implementation (``nm storage`` + ``nm db`` aliases)."""
    from ...storage.health import format_storage_reply, run_housekeeping

    verb = (verb or "status").lower()
    if verb in ("status", "dashboard"):
        data = _health(context)
        _emit(args, data, format_storage_reply(data))
        return 0 if data["ok"] else 1
    if verb == "check":
        data = _health(context, full="full" in [r.lower() for r in rest])
        _emit(args, data, format_storage_reply(
            data, title=f"storage check ({data['mode']})"))
        return 0 if data["ok"] else 1
    if verb == "migrations" or verb == "migrate-status":
        data = _health(context)
        _emit(args, data["migrations"], format_storage_reply(
            data, title="storage migrations"))
        mig = data["migrations"]
        return 1 if mig.get("problems") or mig.get("pending_count") else 0
    if verb == "backups":
        data = _health(context)
        _emit(args, data["backups"], format_storage_reply(
            data, title="storage backups (both systems)"))
        return 0
    if verb == "vacuum":
        before = _health(context)["database"]
        context.db.vacuum()
        context.db.optimize()
        after = _health(context)
        payload = {"before": before, "after": after["database"],
                   "reclaimed_bytes": int(before.get("size_bytes") or 0)
                   - int(after["database"].get("size_bytes") or 0)}
        _emit(args, payload, format_storage_reply(
            {**after, "extra": {
                "vacuum": f"reclaimed {payload['reclaimed_bytes']:,} bytes"}},
            title="storage vacuum done"))
        return 0
    if verb == "optimize":
        context.db.optimize()
        data = _health(context)
        _emit(args, {"optimized": True}, format_storage_reply(
            data, title="storage optimize done"))
        return 0
    if verb == "prune":
        dry = bool(getattr(args, "dry_run", False)) or \
            "dry-run" in [r.lower() for r in rest]
        report = run_housekeeping(context.db, context.settings,
                                  dry_run=dry)
        _emit(args, report,
              f"storage prune {'(dry-run) ' if dry else ''}legs: "
              + "; ".join(f"{k}={v}" for k, v in report["legs"].items()))
        return 0 if report["ok"] else 1
    print("usage: nm storage status|check [full]|vacuum|optimize|"
          "migrations|backups|prune [--dry-run] [--json]",
          file=sys.stderr)
    return 2


def _cmd_storage(args: argparse.Namespace, context: Any) -> int:
    words = list(getattr(args, "task", None) or [])
    verb = words[0] if words else "status"
    try:
        return storage_verb(args, context, verb, words[1:])
    except Exception as exc:  # noqa: BLE001 - fail fast with real error
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
