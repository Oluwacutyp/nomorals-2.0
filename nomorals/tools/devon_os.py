"""Devon OS: the OS control plane (L6 kernel), as a brain tool.

A thin surface over :mod:`nomorals.os` — the organ owns kernel
lifecycle/supervision, the service registry, health monitoring,
sessions, snapshots and resources; the tool only routes arguments and
shapes the reply. It reads the *live* kernel attached by the boot
script when there is one; with no live kernel in this process it says
so and reports the on-disk state (snapshots) instead of inventing a
kernel that is not running.

Actions: status=<live kernel snapshot, or an honest no-kernel report>;
services=<service registry: adopted services, health, restarts>;
health=<health monitor summary + per-check status>;
snapshots=<snapshot list, params=<{limit}>>;
snapshot=<create one, params=<{label, tags}>> (a label is optional);
resources=<resource budgets snapshot, when a live kernel is attached>.
"""

from __future__ import annotations

from typing import Any

# Slice 114: live_kernel lives in core (L1) — the holder moved out of
# os.kernel (L6) so this L4 tool can read the live kernel without an
# upward import. os.kernel re-exports it; do not "fix" this back.
from ..core.live_kernel import live_kernel
from ..core.paths import nm_home
from ..core.policy import Capability

__all__ = ["register", "devon_os", "devon_os_sync"]

_ACTIONS = ("status", "services", "health", "snapshots", "snapshot",
            "resources")


def _params(params: dict | None) -> dict:
    return dict(params or {})


def _no_kernel() -> dict[str, Any]:
    return {
        "ok": False,
        "error": "no live kernel in this process",
        "live_kernel": False,
        "fix": ("start Devon through scripts/run_chat_bot.py, which "
                "attaches the one OSKernel — `nm os` shows the same "
                "state from the CLI"),
    }


def _snapshot_manager() -> Any:
    from ..os.snapshots import SnapshotManager

    # Slice 196: was ``Path.home() / ".nomorals"`` (frozen) — snapshot
    # home/DB ignored NM_HOME. Resolved through the home seam.
    home = nm_home()
    return SnapshotManager(home=home, db_path=home / "nomorals.db")


def devon_os(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """The Devon-OS family, as a plain function (sync)."""
    action = (action or "status").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown devon_os action {action!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    args = _params(kwargs.get("params"))
    kernel = live_kernel()
    if action == "snapshots":
        manager = _snapshot_manager()
        snaps = manager.list()
        limit = int(args.get("limit") or 20)
        return {"ok": True, "live_kernel": kernel is not None,
                "snapshots": [s.to_dict() for s in snaps[:limit]],
                "count": len(snaps)}
    if action == "snapshot":
        manager = _snapshot_manager()
        tags = [str(t) for t in (args.get("tags") or [])]
        if tags:
            snap = manager.create_tagged(str(args.get("label") or ""),
                                         *tags)
        else:
            snap = manager.create(label=str(args.get("label") or ""))
        return {"ok": True, "live_kernel": kernel is not None,
                "snapshot": snap.to_dict()}
    if kernel is None:
        return _no_kernel()
    if action == "status":
        out = kernel.status()
        out["ok"] = True
        out["live_kernel"] = True
        return out
    if action == "services":
        return {"ok": True, "live_kernel": True,
                "services": kernel.services.list_services(),
                "details": kernel.services.describe_all(),
                "started": kernel.services.started_services(),
                "supervising": kernel.supervising,
                "supervision": kernel.supervision_summary()}
    if action == "health":
        return {"ok": True, "live_kernel": True,
                "summary": kernel.health.summary(),
                "checks": kernel.health.check_names(),
                "render": kernel.health.render()}
    # resources
    try:
        resources = kernel.service("resources")
    except Exception:
        resources = None
    if resources is None:
        return {"ok": True, "live_kernel": True,
                "resources": None,
                "note": "no resources service adopted by the live kernel"}
    snapshot = None
    for method in ("snapshot", "status", "budgets"):
        fn = getattr(resources, method, None)
        if callable(fn):
            try:
                snapshot = fn()
            except Exception:  # noqa: BLE001 - best effort
                snapshot = None
            break
    return {"ok": True, "live_kernel": True, "resources": snapshot}


def devon_os_sync(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """Sync entry — the registry, the chat handler and the CLI call this."""
    try:
        return devon_os(action, **kwargs)
    except Exception as exc:  # noqa: BLE001 - chat replies, never traces
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register(registry: Any) -> None:
    """Attach the Devon-OS family to a registry."""
    @registry.register(
        "devon_os",
        description=(
            "Devon's own OS control plane — the L6 kernel that "
            "supervises this process: lifecycle, service registry, "
            "health monitor, snapshots, resources. Actions: status=<"
            "live kernel snapshot, or an honest no-kernel report>; "
            "services=<adopted services, health, restarts>; health=<"
            "health monitor summary + checks>; snapshots=<snapshot "
            "list, params=<{limit}>>; snapshot=<create one, params="
            "<{label, tags}>>; resources=<resource budgets snapshot>. "
            "Reads the live kernel attached at boot — never a fresh, "
            "unstarted one pretending to be live. (The /devonos chat "
            "command and `nm os` CLI drive the same kernel.)"
        ),
        capability=Capability.SYS_CONFIG,
    )
    def devon_os_tool(action: str = "status",
                      params: dict | None = None) -> dict[str, Any]:
        return devon_os_sync(action, params=params)
