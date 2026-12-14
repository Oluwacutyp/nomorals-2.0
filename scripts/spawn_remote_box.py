#!/usr/bin/env python3
"""Remote-box poller bootstrap — the far side of vCPU spawning.

A spawned vCPU is only real when a far box runs the work.  The hub side
(:class:`~nomorals.workspace.spawn.HubEnvelopeRunner`) dispatches
envelopes; this script is what the far box runs to pick them up:

* ``--db PATH`` — poll against a shared mesh database (a SQLite file
  both boxes can open: same machine, NFS/synced folder, or a mounted
  volume).  Default: ``$NM_MESH_DB``, else ``$NM_HOME/nomorals.db``,
  else ``~/.nomorals/nomorals.db``.
* ``--hub-url URL`` — poll against a remote hub over HTTP instead
  (``nm mesh serve`` on the hub box; ``$NM_HUB_URL`` / ``$NM_HUB_TOKEN``
  envs are honoured).  This is the real hub-HTTP path: the poller runs
  :func:`~nomorals.workspace.spawn.poll_and_execute` over a
  :class:`~nomorals.mesh.tasks.TransportTasks` wrapping the
  ``HttpTransport`` — the same runner the hub side uses.

On start the box registers itself in the durable
:class:`~nomorals.workspace.spawn.BoxRegistry` (kind ``hub`` for the
HTTP path, ``mesh`` for the shared-DB path) and heartbeats while it
polls, so the hub's ``/boxes`` surface shows it live, suspect, then
gone if it stops checking in.  ``--once`` runs a single poll round
(smoke-test / cron use); otherwise it loops until Ctrl-C.

Usage (far box)::

    python scripts/spawn_remote_box.py --hub-url http://192.168.1.5:8861
    python scripts/spawn_remote_box.py --db /shared/mesh/nomorals.db --once
    NM_HUB_URL=http://hub:8861 NM_HUB_TOKEN=... python scripts/spawn_remote_box.py

No new transport is invented here: shared-DB polling rides ``MeshTasks``,
HTTP polling rides ``HttpTransport`` + ``TransportTasks``, and execution
is the existing :func:`poll_and_execute`.
"""

from __future__ import annotations

import argparse
import os
import signal
import socket
import sys
import time
from pathlib import Path

# Allow running from a checkout without an install: repo root on sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _resolve_db_path(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    env_db = os.environ.get("NM_MESH_DB", "").strip()
    if env_db:
        return Path(env_db).expanduser()
    home = os.environ.get("NM_HOME", "").strip()
    if home:
        return Path(home).expanduser() / "nomorals.db"
    return Path.home() / ".nomorals" / "nomorals.db"


def _build_tasks(args: argparse.Namespace):
    """Return (tasks, registry_db_or_None, mode_label).

    ``registry_db_or_None`` is the Database the BoxRegistry can be
    built on — only the shared-DB path has one locally; over HTTP the
    registry lives on the hub and registration goes through the hub
    (see :func:`_register_remote`).
    """
    from nomorals.mesh import HttpTransport, MeshTasks
    from nomorals.mesh.tasks import TransportTasks
    from nomorals.storage.db import Database

    if args.hub_url:
        token = args.hub_token or os.environ.get("NM_HUB_TOKEN", "")
        transport = HttpTransport(args.hub_url, token=token,
                                  timeout=args.timeout)
        return TransportTasks(transport), None, "hub-http"
    db_path = _resolve_db_path(args.db)
    if not db_path.exists():
        raise SystemExit(
            f"mesh DB not found: {db_path} — pass --db <path> to the "
            "shared mesh database, or --hub-url <url> for the HTTP hub")
    db = Database(str(db_path))
    return MeshTasks(db), db, "shared-db"


def _register_remote(args: argparse.Namespace, tasks, db) -> str:
    """Register this box; returns the box_id.  Best-effort over HTTP
    (the hub owns the registry there) — a failed registration warns
    but never stops the poller: executing work matters more than the
    registry row, and the row is re-created on the next start."""
    from nomorals.core.profiles import get_profile_kind
    from nomorals.workspace.spawn import (
        BoxRegistry,
        capacity_from_profile,
    )

    node_id = args.node_id or socket.gethostname()
    kind = "hub" if args.hub_url else "mesh"
    box_id = args.box_id or node_id
    profile_kind = ""
    try:
        profile_kind = get_profile_kind()
    except Exception:  # noqa: BLE001 - profile probe is advisory
        profile_kind = ""
    capacity = {}
    try:
        capacity = capacity_from_profile(profile_kind) if profile_kind else {}
    except Exception:  # noqa: BLE001 - capacity is advisory
        capacity = {}
    info = {"profile_kind": profile_kind, "platform": sys.platform,
            "host": node_id}
    if db is not None:
        registry = BoxRegistry(db)
        box = registry.register(
            args.name or node_id, box_id=box_id, kind=kind,
            state="on", platform=sys.platform,
            profile_kind=profile_kind, host=node_id,
            node_id=node_id, capacity=capacity or None)
        registry.heartbeat(box.box_id, info)
        return box.box_id
    # HTTP path: register as a mesh node through the hub so the hub
    # sees the box; the spawn-box row is created by the hub side when
    # it attaches the box (BoxRegistry.sync_from_mesh_node).
    try:
        node = tasks.backend.register(args.name or node_id,
                                      platform=sys.platform,
                                      node_id=node_id)
        return str(getattr(node, "node_id", "") or node_id)
    except Exception as exc:  # noqa: BLE001 - warn, keep polling
        print(f"spawn_remote_box: node registration failed ({exc}); "
              "polling anyway", file=sys.stderr)
        return box_id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="spawn_remote_box",
        description="Run the far side of vCPU spawning: poll the mesh "
                    "for envelopes and execute them.")
    parser.add_argument("--db", default="",
                        help="shared mesh DB path (default: $NM_MESH_DB, "
                             "$NM_HOME/nomorals.db, ~/.nomorals/nomorals.db)")
    parser.add_argument("--hub-url", default="",
                        help="hub URL for the HTTP path "
                             "(default: $NM_HUB_URL)")
    parser.add_argument("--hub-token", default="",
                        help="hub bearer token (default: $NM_HUB_TOKEN)")
    parser.add_argument("--node-id", default="",
                        help="mesh node id (default: hostname)")
    parser.add_argument("--box-id", default="",
                        help="spawn-box id (default: node id)")
    parser.add_argument("--name", default="",
                        help="human box name (default: node id)")
    parser.add_argument("--batch", type=int, default=5,
                        help="envelopes per poll round (default 5)")
    parser.add_argument("--interval", type=float, default=1.0,
                        help="seconds between poll rounds (default 1.0)")
    parser.add_argument("--timeout", type=float, default=15.0,
                        help="HTTP timeout in seconds (hub path, default 15)")
    parser.add_argument("--once", action="store_true",
                        help="one poll round, then exit")
    parser.add_argument("--heartbeat-every", type=float, default=30.0,
                        help="seconds between heartbeats (default 30)")
    args = parser.parse_args(argv)
    args.hub_url = (args.hub_url or os.environ.get("NM_HUB_URL", "")).strip()

    from nomorals.workspace.spawn import poll_and_execute

    try:
        tasks, db, mode = _build_tasks(args)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - startup failure is the message
        print(f"spawn_remote_box: cannot start: {exc}", file=sys.stderr)
        return 2
    node_id = args.node_id or socket.gethostname()
    box_id = _register_remote(args, tasks, db)
    print(f"spawn_remote_box: node={node_id} box={box_id} mode={mode} "
          f"batch={args.batch} interval={args.interval}s "
          f"{'once' if args.once else 'looping'}", flush=True)

    stop = {"flag": False}

    def _on_signal(_signum, _frame):
        stop["flag"] = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _on_signal)
        except (ValueError, OSError):  # noqa: BLE001 - non-main thread
            pass

    total = 0
    rounds = 0
    last_heartbeat = 0.0
    while not stop["flag"]:
        try:
            done = poll_and_execute(tasks, node_id, batch=args.batch)
        except Exception as exc:  # noqa: BLE001 - a bad round never kills the loop
            print(f"spawn_remote_box: poll round failed: {exc}",
                  file=sys.stderr)
            done = 0
        total += done
        rounds += 1
        if done:
            print(f"spawn_remote_box: round {rounds}: executed {done} "
                  f"envelope(s) (total {total})", flush=True)
        if db is not None and time.monotonic() - last_heartbeat >= args.heartbeat_every:
            try:
                from nomorals.workspace.spawn import BoxRegistry

                BoxRegistry(db).heartbeat(box_id, {"host": node_id})
                last_heartbeat = time.monotonic()
            except Exception:  # noqa: BLE001 - heartbeat is advisory
                pass
        if args.once:
            break
        deadline = time.monotonic() + max(0.0, args.interval)
        while not stop["flag"] and time.monotonic() < deadline:
            time.sleep(min(0.2, deadline - time.monotonic()))
    print(f"spawn_remote_box: stopping after {rounds} round(s), "
          f"{total} envelope(s) executed", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
