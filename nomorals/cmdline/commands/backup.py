"""``nm backup`` — BOTH backup systems, labelled.

Default verbs (list/verify/prune/--create/--restore/--push) target
the LOCAL BackupManager snapshots. ``ship``/``drill`` target the
COORDINATOR (encrypted offsite generations) through the same path
as ``python -m nomorals.backup ship`` and the daily job. ``run``
is an alias of ship; ``run local`` / ``verify local`` name the local
system explicitly. Every output names its system.
"""

from __future__ import annotations

__all__ = [
    "_cmd_backup",
    "_cmd_backup_coordinator",
]

import argparse
import json
from typing import Any

from ..emit import _emit


def _cmd_backup(args: argparse.Namespace, context: Any) -> int:
    from ...storage.health import local_backup_manager

    verb = getattr(args, "verb", None)
    system = str(getattr(args, "system", "") or "").lower()
    if verb in ("ship", "drill") or (verb == "run" and system != "local"):
        return _cmd_backup_coordinator(args, context, verb)
    if system == "coordinator" and verb in ("list", "verify"):
        # Explicit coordinator naming must never fall through to local.
        from ...storage.health import storage_health

        backups = storage_health(
            context.db, context.settings)["backups"]["coordinator"]
        if verb == "list":
            _emit(args, {"system": "coordinator", **backups},
                  "[coordinator] generations: "
                  + (", ".join(g["name"]
                               for g in backups["generations"])
                     or "none"))
            return 0
        problems = list(backups["problems"])
        if not backups["count"]:
            problems.append("no coordinator generations to verify")
        _emit(args, {"system": "coordinator", "problems": problems,
                     "latest": backups["latest"]},
              "[coordinator] " + ("\n".join(problems) if problems
                                  else f"manifest OK ({backups['latest']}); "
                                       "full proof: nm backup drill"))
        return 1 if problems else 0
    manager = local_backup_manager(context.db, context.settings)
    if verb == "run":  # run local
        args.create = True
    if verb == "verify":
        args.verify = True
    if verb == "prune":
        removed = manager.rotate()
        _emit(args, {"system": "local", "removed": removed},
              "[local] " + ("\n".join(removed) if removed
                            else "nothing to prune"))
        return 0
    if args.create:
        info = manager.create(label="cli")
        manager.rotate()
        _emit(args, {"system": "local", **info.to_dict()},
              f"[local] created {info.name} ({info.size} bytes)")
        return 0
    if args.verify:
        problems = manager.verify()
        _emit(args, {"system": "local", "problems": problems},
              "[local] " + ("\n".join(problems) if problems
                            else "backup verified clean"))
        return 1 if problems else 0
    if args.restore:
        result = manager.restore(args.restore)
        if isinstance(result, dict):
            # Document-dump backup (Mongo-primary install): restored
            # through the seam into the active document store.
            _emit(args, result,
                  f"restored {result['documents']} documents from "
                  f"{result['backup']} into the document store")
        else:
            _emit(args, {"restored": str(result)}, f"restored to {result}")
        return 0
    if args.push:
        result = manager.push_to_git()
        _emit(args, result, f"push: {result}")
        return 0 if result.get("pushed") else 1
    entries = manager.list()
    payload = {"system": "local",
               "backups": [e.to_dict() for e in entries]}
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0
    if not entries:
        print("[local] no backups (coordinator generations: "
              "nm storage backups)")
        return 0
    print("[local] BackupManager snapshots:")
    for entry in entries:
        print(f"{entry.name}  {entry.size:>10} bytes  schema v{entry.schema_version}  {entry.label}")
    return 0


def _cmd_backup_coordinator(args: argparse.Namespace, context: Any,
                            verb: str) -> int:
    """``nm backup ship|run|drill`` — the coordinator (encrypted offsite)."""
    from ...tools.backup import _build_coordinator

    try:
        coordinator = _build_coordinator(context)
        if verb == "drill":
            report = coordinator.run_drill(
                backup_id=str(getattr(args, "system", "") or "")
                if str(getattr(args, "system", "")).startswith("backup-")
                else "")
            _emit(args, {"system": "coordinator", "ok": bool(report.ok),
                         "backup_id": report.backup_id,
                         "summary": report.summary()},
                  f"[coordinator] drill {report.summary()}")
            return 0 if report.ok else 1
        result = coordinator.run_backup(label="cli")
    except Exception as exc:  # noqa: BLE001 - clean CLI error
        print(f"[coordinator] backup {verb} failed: "
              f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    payload = {"system": "coordinator",
               "backup_id": result.get("backup_id"),
               "shipped": bool(result.get("shipped")),
               "queued": bool(result.get("queued")),
               "manifest_pushed": bool(result.get("manifest_pushed")),
               "total_encrypted_bytes": result.get(
                   "total_encrypted_bytes", 0),
               "reason": result.get("reason", "")}
    _emit(args, payload,
          f"[coordinator] generation {payload['backup_id']}: "
          f"{'shipped' if payload['shipped'] else 'queued' if payload['queued'] else 'done'} "
          f"({payload['total_encrypted_bytes']} encrypted bytes)")
    return 0
