"""``nm workspace`` — the virtual CPU farm from a console.

The old ``nm workspace`` was a stub that printed "Workspace ready"
and nothing else.  This is the real surface, mirroring chat
``/workspace`` and the ``workspace_status`` / ``workspace_control``
brain tools over the same :class:`~nomorals.workspace.Workspace`:

* ``nm workspace`` / ``nm workspace status`` — the whole farm
* ``nm workspace scale <n> | up | down`` — resize the pool
* ``nm workspace pause|resume <vcpu> | add <kind> | remove <vcpu>``
* ``nm workspace remote [status]`` — the cross-machine farm
* ``nm workspace remote register <name> <host> [caps,comma] [gpu]``
* ``nm workspace remote unregister <name>``
* ``nm workspace vcpu|util|idle`` — utilization dashboard: fleet
  busy/idle %, per-core tasks, virtual-farm cores, labelled idle
  work, borrowing, and department-pool migration (wave 16: pools
  on the shared farm vs private opt-out vs fallback, threads
  avoided).  Also folded into ``status``.
"""
from __future__ import annotations

__all__ = [
    "_cmd_workspace",
]

import argparse
import json
from typing import Any

from ..emit import _emit


def _ws(context: Any) -> Any:
    ws = getattr(context, "workspace", None)
    if ws is None:
        from ...workspace import Workspace

        ws = Workspace(context)
        try:
            setattr(context, "workspace", ws)
        except Exception:  # noqa: BLE001 - cache is best-effort
            pass
    return ws


def _utilization(context: Any, ws: Any) -> dict[str, Any]:
    """Utilization dashboard data: existing fleet + virtual farm.

    Answers Stephanie's "vCPU always idle, what's the use" with
    numbers: fleet busy/idle %, per-core tasks/queue, and — when a
    virtual farm is attached to the context — virtual cores on
    physical threads, labelled idle-work share, borrowing routes."""
    st = ws.status()
    details = st.get("details") or []
    fleet_busy = st.get("fleet_busy", 0.0)
    out: dict[str, Any] = {
        "fleet": {
            "vcpus": st.get("vcpus"), "lane_occupancy_pct": round(100 * fleet_busy, 2), "lane_occupancy_is_synthetic": True, "busy_pct": round(100 * fleet_busy, 2),
            "idle_pct": round(100 * (1 - fleet_busy), 2),
            "queued": st.get("queued_total"),
            "dispatched": (st.get("stats") or {}).get("dispatched"),
            "cores": [{"id": d["id"], "status": d["status"],
                       "lane_occupancy_pct": round(100 * d["busy_fraction"], 2), "busy_pct": round(100 * d["busy_fraction"], 2),
                       "idle_pct": round(100 * (1 - d["busy_fraction"]), 2),
                       "queue": d["queue"],
                       "tasks": d["stats"]["tasks_run"]}
                      for d in details],
        },
        "virtual_farm": None, "idle_work": None, "borrow": None,
        "department_pools": None,
        "why_idle": "",
    }
    farm = getattr(context, "virtual_farm", None)
    adapter = getattr(context, "runtime_vcpu_adapter", None)
    if farm is None and adapter is not None:
        farm = getattr(adapter, "virtual_farm", None)
    # Wave 16: department pools ride the shared farm by default,
    # so the dashboard finds it even when no adapter was attached
    # to this context — and reports migrated vs private pools.
    pools = None
    try:
        from ...core.lanes import department_pool_stats, peek_shared_farm
        pools = department_pool_stats()
        if farm is None:
            farm = peek_shared_farm()
    except Exception:  # noqa: BLE001 - dashboard never breaks
        pools = {"error": "department pool stats unavailable"}
    out["department_pools"] = pools
    if pools and pools.get("active_farm_pools"):
        out["why_idle"] = (
            f"{pools['active_farm_pools']} department pool(s) ride "
            f"the shared farm ({pools['active_private_pools']} "
            f"private opt-out, {pools['active_fallback_pools']} "
            "fallback); remaining idle slices fill with labelled "
            "prefetch/indexing/evals/learning/cache-warming/"
            "speculative work via IdleWorkRegistry.")
    else:
        out["why_idle"] = (
            "no department pool is riding the farm yet in this "
            "process (pools migrate on construction; NM_DEPT_FARM=off "
            "or per-department opt-out keeps private threads). "
            "Idle slices fill with labelled prefetch/indexing/evals/"
            "learning/cache-warming/speculative work via "
            "IdleWorkRegistry.")
    if farm is not None:
        try:
            out["virtual_farm"] = farm.stats()
        except Exception:  # noqa: BLE001 - dashboard never breaks
            out["virtual_farm"] = {"error": "virtual farm stats unavailable"}
    registry = getattr(context, "idle_registry", None)
    if registry is None and adapter is not None:
        registry = getattr(adapter, "idle_registry", None)
    if registry is not None:
        try:
            out["idle_work"] = registry.status()
        except Exception:  # noqa: BLE001
            out["idle_work"] = {"error": "idle registry unavailable"}
    borrow = getattr(context, "borrow_farm", None)
    if borrow is None and adapter is not None:
        borrow = getattr(adapter, "borrow_farm", None)
    if borrow is not None:
        try:
            out["borrow"] = {k: v for k, v in borrow.status().items()
                             if k != "local"}
        except Exception:  # noqa: BLE001
            out["borrow"] = {"error": "borrow status unavailable"}
    return out


def _utilization_line(util: dict[str, Any]) -> str:
    fleet = util["fleet"]
    line = (f"vcpu fleet: {fleet['vcpus']} lane core(s) lane-occupancy "
            f"{fleet['lane_occupancy_pct']:.1f}% (synthetic, not host CPU) "
            f"lane-idle {100 - fleet['lane_occupancy_pct']:.1f}% "
            f"queued {fleet['queued']} dispatched {fleet['dispatched']}")
    vf = util.get("virtual_farm")
    if vf and "utilization" in vf:
        u = vf["utilization"]
        if u.get("status_text"):
            line += f" | virtual farm: {u['status_text']}"
        else:
            line += (f" | virtual farm: {u['virtual_cores']} vcores on "
                     f"{u['physical_threads']} thread(s) (+owner lane) "
                     f"lane-occupancy {u.get('lane_busy_pct', u['busy_pct']):.1f}% "
                     f"(synthetic, not host CPU) steals {u['steals']} "
                     f"preemptions {u['preemptions']}")
    else:
        line += " | virtual farm: not attached to this context"
    pools = util.get("department_pools") or {}
    if pools.get("active_pools") is not None:
        line += (f" | dept pools: {pools['active_farm_pools']}/"
                 f"{pools['active_pools']} on farm "
                 f"({pools['active_private_pools']} private, "
                 f"{pools['active_fallback_pools']} fallback) "
                 f"threads avoided "
                 f"{pools['private_threads_avoided_active']} "
                 f"net saved {pools['net_threads_saved_active']}")
    return line


def _cmd_workspace(args: argparse.Namespace, context: Any) -> int:
    """``nm workspace`` — farm status, scaling, remote workers."""
    action = (getattr(args, "action", "") or getattr(args, "workspace_action", "") or "status").lower()
    value = (getattr(args, "value", "") or "").strip()
    extra = list(getattr(args, "extra", None) or [])
    ws = _ws(context)

    if action == "status":
        st = ws.status()
        st["utilization"] = _utilization(context, ws)
        _emit(args, st, ws.summary_line() + "\n"
              + _utilization_line(st["utilization"]))
        return 0
    if action in ("vcpu", "util", "utilization", "idle"):
        util = _utilization(context, ws)
        _emit(args, util, _utilization_line(util))
        return 0
    if action == "scale":
        try:
            n = int(value)
        except ValueError:
            _emit(args, {"error": "scale needs a number"},
                  "usage: nm workspace scale <n>")
            return 2
        n = ws.scale_to(n)
        _emit(args, {"vcpus": n}, f"farm resized to {n} vcpu(s)")
        return 0
    if action == "up":
        _emit(args, {"vcpus": ws.scale_up(1)}, ws.summary_line())
        return 0
    if action == "down":
        _emit(args, {"vcpus": ws.scale_down(1)}, ws.summary_line())
        return 0
    if action in ("pause", "resume") and value:
        vcpu = ws.get(value)
        if vcpu is None:
            _emit(args, {"error": f"unknown vcpu {value!r}"},
                  f"no core named {value!r}")
            return 1
        (vcpu.pause() if action == "pause" else vcpu.resume())
        _emit(args, {"vcpu": value, "status": vcpu.status},
              f"{value} is now {vcpu.status}")
        return 0
    if action == "add" and value in {"io", "cpu", "balanced"}:
        vcpu = ws.add_vcpu(kind=value)
        _emit(args, {"added": vcpu.name, "kind": vcpu.kind},
              f"attached {vcpu.name} ({vcpu.kind})")
        return 0
    if action == "remove" and value:
        ok = ws.remove_vcpu(value)
        _emit(args, {"removed": ok},
              f"{value} detached" if ok else f"could not remove {value!r}")
        return 0 if ok else 1
    if action == "boxes":
        boxes = ws.status().get("boxes")
        if not boxes:
            _emit(args, {"boxes": None}, "no boxes attached yet")
        else:
            _emit(args, boxes, ws.summary_line())
        return 0
    if action == "spawn":
        parts = [value] + extra
        if len(parts) < 2 or not parts[1].isdigit():
            _emit(args, {"error": "spawn needs <box> <n>"},
                  "usage: nm workspace spawn <box> <n>")
            return 2
        try:
            n = ws.box_farm().spawn_workers(parts[0], int(parts[1]))
        except (KeyError, RuntimeError) as exc:
            _emit(args, {"error": str(exc)}, f"spawn failed: {exc}")
            return 1
        _emit(args, {"spawned": n, "box": parts[0]},
              f"spawned {n} worker process(es) on {parts[0]}")
        return 0
    if action == "shed" and value:
        try:
            res = ws.shed_box(value)
        except KeyError as exc:
            _emit(args, {"error": str(exc)}, f"shed failed: {exc}")
            return 1
        _emit(args, res,
              f"shed {value}: {len(res.get('requeued', []))} re-queued, "
              f"{len(res.get('parked', []))} parked")
        return 0
    if action == "workers":
        from ...workspace.spawn import spawn_metrics_summary

        boxes = ws.status().get("boxes")
        _emit(args, {"boxes": boxes,
                     "metrics": spawn_metrics_summary()},
              ws.summary_line())
        return 0
    if action == "metrics" and value in ("vcpu", "util", "idle"):
        util = _utilization(context, ws)
        _emit(args, util, _utilization_line(util))
        return 0
    if action == "metrics":
        from ...workspace.spawn import (
            spawn_metrics_summary, spawn_prometheus)

        prom = spawn_prometheus()
        _emit(args, spawn_metrics_summary(),
              prom or "no vcpu_spawn metrics recorded yet")
        return 0
    if action == "remote":
        parts = [p for p in ([value] if value else []) + extra if p]
        sub = parts[0].lower() if parts else "status"
        if sub == "status":
            st = ws.remote_status()
            _emit(args, st, json.dumps(st, indent=2, default=str))
            return 0
        if sub == "register" and len(parts) >= 3:
            name, host = parts[1], parts[2]
            caps = [c for c in (parts[3].split(",") if len(parts) > 3
                                else ["cpu"]) if c]
            gpu = len(parts) > 4 and parts[4].lower() in {
                "1", "true", "yes", "gpu"}
            worker = ws.attach_remote_worker(name, host=host,
                                             capabilities=caps, gpu=gpu)
            _emit(args, {"registered": worker},
                  f"registered remote worker {name} on {host} "
                  f"({', '.join(worker['capabilities'])})")
            return 0
        if sub == "unregister" and len(parts) >= 2:
            ok = ws.detach_remote_worker(parts[1])
            _emit(args, {"unregistered": ok},
                  f"{parts[1]} removed" if ok
                  else f"no remote worker {parts[1]!r}")
            return 0 if ok else 1
        _emit(args, {"error": "remote needs status | register <name> "
                              "<host> [caps,comma] [gpu] | "
                              "unregister <name>"},
              "usage: nm workspace remote [status|register|unregister] …")
        return 2
    _emit(args, {"error": f"unknown action {action!r}"},
          "usage: nm workspace [status|scale <n>|up|down|pause|resume|"
          "add|remove|remote …|boxes|spawn <box> <n>|shed <box>|workers|"
          "metrics|vcpu|util|idle]")
    return 2
