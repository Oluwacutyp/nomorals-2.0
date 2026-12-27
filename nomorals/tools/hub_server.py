"""Hub server: Devon's device hub (mesh + sync over one listener).

A thin surface over :mod:`nomorals.hub.server` — the organ owns the
HTTP listener, bearer auth, long-poll and the mesh/sync routes; the
tool only routes arguments and shapes the reply.

This is the *device* hub. It is NOT the MediaHub: chat ``/hub`` and
``nm hub`` are the media surface, and this tool is deliberately named
``hub_server`` (chat ``/hubserver``, CLI ``nm hubserver``) so the two
never collide.

Actions: status=<this process's hub: running?, url, limits>;
config=<effective limits after env overrides, without starting
anything>; serve=<start the hub in this process, params=<{host, port,
token}> — bearer token required off loopback>; stop=<stop this
process's hub>.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..hub.server import HubServer, hub_config
from ..hub.server import serve as _serve
from ..storage.db import Database

__all__ = ["register", "hub_server", "hub_server_sync"]

_ACTIONS = ("status", "config", "serve", "stop")

#: The hub this process started, if any. One hub per process.
_HUB: HubServer | None = None


def _params(params: dict | None) -> dict:
    if params is None:
        return {}
    if isinstance(params, str) or not isinstance(params, dict):
        raise ValueError("params must be an object")
    return dict(params)


def _db(home: str | None = None) -> Database:
    # Blank env never means cwd; explicit home (hub_query seam)
    # wins.  Only serve reaches here, so creating is a write.
    raw = (home or "").strip() or (os.environ.get("NM_HOME")
           or "").strip() or (os.environ.get("NOMORALS_HOME")
           or "").strip()
    home_path = Path(raw).expanduser() if raw else \
        Path.home() / ".nomorals"
    if home_path.is_symlink() or (home_path / "nomorals.db").is_symlink():
        raise ValueError("hub home/database is a symlink — refused")
    home_path.mkdir(parents=True, exist_ok=True)
    return Database(str(home_path / "nomorals.db"))


def hub_server(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """The hub-server family, as a plain function (sync)."""
    global _HUB
    if action is not None and not isinstance(action, str):
        raise ValueError("action must be a string")
    action = str(action or "status").strip().lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown hub_server action {action!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    args = _params(kwargs.get("params"))
    if action == "config":
        cfg = hub_config()
        return {"ok": True, "config": cfg,
                "defaults": {"max_body_bytes": 8 * 1024 * 1024,
                             "pull_max_limit": 5000,
                             "max_wait_seconds": 60.0},
                "unlimited_means": "0 = unlimited for max_body_bytes / "
                                   "pull_max_limit",
                "env": ["NM_HUB_MAX_BODY_BYTES", "NM_HUB_PULL_MAX_LIMIT",
                        "NM_HUB_MAX_WAIT_SECONDS"]}
    if action == "status":
        if _HUB is None:
            cfg = hub_config()
            return {"ok": True, "running": False,
                    "note": "no hub server running in this process — "
                            "serve starts one (127.0.0.1:8861 by default)",
                    "config": cfg}
        return {"ok": True, **_HUB.status_dict()}
    if action == "serve":
        if _HUB is not None and _HUB.status_dict()["running"]:
            return {"ok": True, "already_running": True,
                    **_HUB.status_dict()}
        raw_host = args.get("host", kwargs.get("host"))
        if raw_host is not None and not isinstance(raw_host, str):
            raise ValueError("host must be a string")
        host = (raw_host or "").strip() or "127.0.0.1"
        raw_port = args.get("port", kwargs.get("port"))
        if raw_port is None:
            port = 8861
        elif isinstance(raw_port, bool) or not isinstance(raw_port, int):
            raise ValueError("port must be an integer (0 = ephemeral)")
        elif not 0 <= raw_port <= 65535:
            raise ValueError("port must be 0-65535 (0 = ephemeral)")
        else:
            port = raw_port  # 0 is real, never laundered to 8861
        for _f in ("max_body_bytes", "pull_max_limit"):
            _v = args.get(_f)
            if _v is not None and (isinstance(_v, bool)
                                   or not isinstance(_v, int)
                                   or _v < 0):
                raise ValueError(f"{_f} must be an integer >= 0 "
                                 "(0 = unlimited)")
        raw_token = args.get("token", kwargs.get("token"))
        if raw_token is not None and not isinstance(raw_token, str):
            raise ValueError("token must be a string")
        token = raw_token or ""
        _HUB = _serve(_db(kwargs.get("home")), host=host, port=port, token=token,
                      max_body_bytes=(None if args.get("max_body_bytes")
                                      is None
                                      else int(args["max_body_bytes"])),
                      pull_max_limit=(None if args.get("pull_max_limit")
                                      is None
                                      else int(args["pull_max_limit"])))
        return {"ok": True, "started": True, **_HUB.status_dict()}
    # stop
    if _HUB is None:
        return {"ok": True, "running": False,
                "note": "no hub server running in this process"}
    url = _HUB.url
    _HUB.stop()
    _HUB = None
    return {"ok": True, "stopped": True, "was": url}


def hub_server_sync(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """Sync entry — the registry, the chat handler and the CLI call this."""
    try:
        return hub_server(action, **kwargs)
    except Exception as exc:  # noqa: BLE001 - chat replies, never traces
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register(registry: Any) -> None:
    """Attach the hub-server family to a registry."""
    @registry.register(
        "hub_server",
        description=(
            "Devon's device hub server — mesh + sync over one stdlib "
            "HTTP listener (NOT the MediaHub: /hub and `nm hub` are "
            "the media surface). Actions: status=<this process's hub: "
            "running?, url, limits>; config=<effective limits after "
            "env overrides, without starting anything>; serve=<start "
            "the hub in this process, params=<{host, port, token}> — "
            "a bearer token is required off loopback>; stop=<stop this "
            "process's hub>. Limits are configurable: "
            "NM_HUB_MAX_BODY_BYTES / NM_HUB_PULL_MAX_LIMIT / "
            "NM_HUB_MAX_WAIT_SECONDS, 0 = unlimited for the first two. "
            "(The /hubserver chat command and `nm hubserver` CLI drive "
            "the same hub.)"
        ),
        capability=Capability.SYS_CONFIG,
    )
    def hub_server_tool(action: str = "status",
                        params: dict | None = None) -> dict[str, Any]:
        return hub_server_sync(action, params=params)
