"""``nm power`` — power mode controls."""

from __future__ import annotations

__all__ = [
    "_cmd_power",
]

import argparse
import getpass
import sys
from typing import Any



def _cmd_power(args: argparse.Namespace, context: Any) -> int:
    """Power mode via the owner seal (secure prompts, nothing echoed)."""
    action = args.power_action or "status"
    # The scheduler organ needs no power-mode context: route it before
    # the seal consult so `nm power scheduler` works from any shell.
    if action == "scheduler":
        return _power_scheduler(args)
    from ...agents.power import power_mode_for

    power = power_mode_for(context)
    if action == "status":
        s = power.status()
        print("power mode: " + ("ACTIVE" if s["active"] else "locked"))
        if s["active"]:
            print(f"unlocked by {s['unlocked_by']}")
        return 0
    if action == "battery":
        return _power_battery(args)
    if action == "lock":
        result = power.lock(actor="cli")
        print(result.get("message", ""))
        return 0
    if action == "unlock":
        identity = input("identity: ").strip()
        secret = getpass.getpass("passphrase: ")
        result = power.unlock(secret, actor="cli", identity=identity)
        print(result.get("message", ""))
        return 0 if result.get("ok") else 1
    print(f"unknown power action: {action}", file=sys.stderr)
    return 2


def _power_battery(args: argparse.Namespace) -> int:
    """Battery/thermal status from the power monitor (nomorals.power)."""
    import json

    from ...os.resources import ResourceManager
    from ...power import PowerMonitor

    # L7 (CLI) wires the L6 sampler into the L5 monitor.
    monitor = PowerMonitor(sampler=ResourceManager)
    st = monitor.status()
    as_json = bool(getattr(args, "json", False))
    if as_json:
        print(json.dumps(st.to_dict(), indent=2, default=str))
        return 0
    d = st.to_dict()
    bat = d["battery_pct"]
    print(f"battery: {bat:.0f}%" if bat is not None else "battery: unknown")
    print(f"thermal: {d['thermal_state'] or 'unknown'}")
    print(f"throttled: {d['throttled']}")
    print(f"ok: {d['ok']}")
    print(f"defer heavy work: {st.should_defer_heavy}")
    for r in d["reasons"]:
        print(f"  - {r}")
    return 0


def _power_scheduler(args: argparse.Namespace) -> int:
    """``nm power scheduler`` — the revived power-aware scheduler.

    status | enqueue <type> | poll | deferred | ledger | tick.
    This is the scheduler organ (nomorals.power); ``nm power`` itself
    stays the owner-seal power mode, ``nm power battery`` the monitor.
    """
    import json

    from ...tools.power import power_sync

    verb = (getattr(args, "scheduler_verb", None) or "status").lower()
    as_json = bool(getattr(args, "json", False))
    params: dict[str, Any] = {}
    if verb == "enqueue":
        task_type = getattr(args, "task_type", None) or ""
        if not task_type:
            print("usage: nm power scheduler enqueue <type> "
                  "[--class light|medium|heavy] [--tier T]",
                  file=sys.stderr)
            return 2
        params = {
            "task_type": task_type,
            "power_class": getattr(args, "power_class", None) or "light",
            "tier": getattr(args, "tier", None) or "background",
        }
    elif verb == "poll":
        params = {"worker": getattr(args, "worker", None) or "cli",
                  "batch": int(getattr(args, "batch", 5) or 5)}
    elif verb == "deferred":
        params = {"power_class": getattr(args, "power_class", None)}
    elif verb in ("status", "ledger", "tick"):
        params = {}
    else:
        print("usage: nm power scheduler "
              "status|enqueue <type>|poll|deferred|ledger|tick",
              file=sys.stderr)
        return 2
    result = power_sync(action=verb, params=params)
    if as_json:
        print(json.dumps(result, indent=2, default=str))
        return 0 if result.get("ok") else 1
    if not result.get("ok"):
        print(f"power scheduler: {result.get('error')}", file=sys.stderr)
        return 1
    if verb == "status":
        print(result.get("summary", ""))
        return 0
    if verb == "enqueue":
        print(f"queued {params['task_type']} "
              f"({params['power_class']}/{params['tier']}) — "
              f"job {result.get('job_id')}")
        return 0
    if verb == "poll":
        tasks = result.get("tasks", [])
        if not tasks:
            print("no tasks may run right now")
            return 0
        for task in tasks:
            print(f"{task.get('job_id')}: {task.get('task_type')} "
                  f"({task.get('power_class')}/{task.get('tier')})")
        return 0
    if verb == "deferred":
        tasks = result.get("tasks", [])
        if not tasks:
            print("nothing deferred — all classes flowing")
            return 0
        for task in tasks:
            print(f"{task.get('task_type')} "
                  f"({task.get('power_class')}/{task.get('tier')}) — "
                  f"{task.get('defer_reason') or 'power plan'}, "
                  f"retry in {task.get('retry_in_s', 0):.0f}s "
                  f"[deferred ×{task.get('deferred', 0)}]")
        return 0
    if verb == "ledger":
        energy = result.get("energy", {})
        if not energy:
            print("energy ledger empty — no task runs yet")
            return 0
        for name, stats in sorted(energy.items()):
            print(f"{name}: {stats.get('runs')} runs, "
                  f"~{stats.get('estimated_wh_per_run')} Wh/run")
        return 0
    # tick
    print("power tick:")
    print(f"  flowing: {', '.join(result.get('flowing_classes', []))}")
    print(f"  deferred: medium "
          f"{result.get('deferred', {}).get('medium', 0)}, heavy "
          f"{result.get('deferred', {}).get('heavy', 0)}")
    print(f"  {result.get('hint')}")
    return 0
