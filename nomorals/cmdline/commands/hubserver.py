"""``nm hubserver`` — the device hub server from the console.

This is the *device* hub (mesh + sync over one listener). It is NOT
the MediaHub: ``nm hub`` is the media surface, and this command is
deliberately named ``hubserver`` so the two never collide.

``status``/``config`` are read-only. ``serve`` runs the hub in the
foreground (Ctrl-C stops it) — the same server ``nm mesh serve``
runs. ``stop`` only stops a hub this process started via the brain
tool; a foreground ``serve`` is stopped with Ctrl-C.
"""

from __future__ import annotations

__all__ = [
    "_cmd_hubserver",
    "_cmd_hubserver_serve",
]

import argparse
import json
import sys
from typing import Any


def _cmd_hubserver(args: argparse.Namespace, context: Any) -> int:
    """``nm hubserver status|config|serve|stop [--json]``."""
    from ...hub.query import hub_query

    action = (getattr(args, "hubserver_action", None)
              or "status").lower().replace("-", "_")
    as_json = bool(getattr(args, "json", False))
    if action == "serve":
        return _cmd_hubserver_serve(args, context)
    if action in ("status", "config", "actions", "routes",
                  "discover", "receipts", "verify_chain",
                  "gateway_servers", "openapi_servers", "doctor",
                  "health", "metrics", "learning", "lanes",
                  "department", "qa", "capabilities", "home"):
        result = hub_query(action, context=context)
    elif action == "stop":
        result = hub_query("stop", confirm=True, context=context)
    else:
        print("usage: nm hubserver status | config | actions | "
              "routes | discover | receipts | verify-chain | "
              "doctor | health | serve [--host H] [--port P] | stop",
              file=sys.stderr)
        return 2
    if not result.get("ok"):
        print(result.get("reply") or result.get("error"),
              file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(result, indent=2, default=str))
        return 0
    if action == "config":
        cfg = result.get("config", {})
        print("hubserver limits (0 = unlimited):")
        print(f"  max body bytes: {cfg.get('max_body_bytes')}")
        print(f"  pull max limit: {cfg.get('pull_max_limit')}")
        print(f"  max wait: {cfg.get('max_wait_seconds')}s")
        print("  env: NM_HUB_MAX_BODY_BYTES, NM_HUB_PULL_MAX_LIMIT, "
              "NM_HUB_MAX_WAIT_SECONDS")
        return 0
    if action == "stop":
        if result.get("stopped"):
            print(f"hubserver: stopped (was {result.get('was')})")
        else:
            print("hubserver: not running in this process")
        return 0
    if not result.get("running"):
        print("hubserver: not running in this process")
        print(f"  {result.get('note')}")
        return 0
    print("hubserver: running")
    print(f"  url: {result.get('url')}")
    print(f"  uptime: {result.get('uptime_seconds')}s")
    print("  max body: " + ("unlimited" if result.get(
        "max_body_bytes_unlimited") else
        f"{result.get('max_body_bytes')} bytes"))
    print("  pull limit: " + ("unlimited" if result.get(
        "pull_max_limit_unlimited") else str(result.get("pull_max_limit"))))
    print(f"  max wait: {result.get('max_wait_seconds')}s")
    return 0


def _cmd_hubserver_serve(args: argparse.Namespace, context: Any) -> int:
    """Foreground hub server — the same server ``nm mesh serve`` runs."""
    from ...hub import serve
    from ...storage.db import Database

    settings = getattr(context, "settings", None)
    hub_cfg = getattr(settings, "hub", None)
    host = getattr(args, "host", None) or (
        getattr(hub_cfg, "bind_host", "") or "127.0.0.1")
    try:
        port = int(getattr(args, "port", None) or (
            getattr(hub_cfg, "port", 0) or 8861))
    except ValueError:
        print("--port must be an integer", file=sys.stderr)
        return 2
    token = (getattr(hub_cfg, "token", "") or "").strip()
    db = getattr(context, "db", None)
    own_db = False
    if db is None:
        from pathlib import Path
        home = Path.home() / ".nomorals"
        home.mkdir(parents=True, exist_ok=True)
        db = Database(str(home / "nomorals.db"))
        own_db = True
    try:
        print(f"hubserver: serving on http://{host}:{port} "
              "(Ctrl-C to stop)", flush=True)
        serve(db, host=host, port=port, token=token,
              background=False)
    except ValueError as exc:
        print(f"hubserver serve: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # noqa: E106 - deliberate top-level hook
        print("\nstopped")
        return 0
    finally:
        if own_db:
            db.close()
    return 0
