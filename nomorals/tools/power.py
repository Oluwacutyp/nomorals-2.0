"""Power: battery/thermal-aware scheduling, as a brain tool.

A thin surface over :mod:`nomorals.power` — the organ owns the
monitor (sysfs/thermal sampling + degradation ladder), the
power-aware scheduler (light/medium/heavy classes, tier shedding,
subsystem budgets, durable deferral, energy ledger) and the backoff
policies; the tool only routes arguments and shapes the reply.

This is the *revival* of the headline scheduler: it was tested but
had zero external callers. Now the tick job (``power tick``, every
5m), this tool and ``nm power scheduler`` all drive the same
:class:`nomorals.power.scheduler.PowerAwareScheduler` over the shared
database, so heavy work genuinely waits for good power — and the
tick says, by name, what is waiting and why.

Actions: status=<live battery/thermal/degradation>;
scheduler=<queue counts per class, deferred, budgets, energy, hint>;
enqueue=<queue a power task, params=<{task_type, payload,
power_class, tier, subsystem, priority, constraints, preemptible,
max_deferrals, deadline}>>; poll=<claim tasks that may run now,
params=<{worker, batch, force_heavy, force}>>; complete=<finish a
claimed task, params=<{job_id, result}>>; fail=<fail a claimed task,
params=<{job_id, error, retry}>>; deferred=<waiting tasks,
params=<{power_class}>>; ledger=<energy ledger summary>;
tick=<run one power tick now (the same tick the scheduler runs)>.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from ..power.config import power_config, scheduler_kwargs
from ..power.jobs import run_power_tick_once, shared_scheduler
from ..power.monitor import PowerMonitor

__all__ = ["register", "power", "power_sync", "power_query",
           "format_power_query"]

_ACTIONS = ("status", "scheduler", "enqueue", "poll", "complete", "fail",
            "deferred", "ledger", "tick")


def _params(params: dict | None) -> dict:
    return dict(params or {})


def power(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """The power family, as a plain function (sync)."""
    action = (action or "status").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown power action {action!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    args = _params(kwargs.get("params"))
    if action == "status":
        # The monitor must measure, not fail open: wire the real
        # on-machine sampler (ResourceManager, the same sampler the
        # `nm power battery` CLI uses). A bare PowerMonitor() always
        # answers "ok" with no battery/thermal — that was the bug.
        try:
            from ..os.resources import ResourceManager

            monitor = PowerMonitor(sampler=ResourceManager)
        except Exception:  # noqa: BLE001 - fall back, labelled honestly
            monitor = PowerMonitor()
        st = monitor.status()
        out = st.to_dict()
        out["ok"] = True
        out["should_defer_heavy"] = st.should_defer_heavy
        out["should_defer_medium"] = st.should_defer_medium
        out["config"] = power_config()
        return out
    if action == "tick":
        return run_power_tick_once()
    sched = shared_scheduler()
    if action == "scheduler":
        out = sched.stats()
        out["ok"] = True
        out["summary"] = sched.summary()
        out["hint"] = sched.next_window_hint()
        out["config"] = power_config()
        return out
    if action == "enqueue":
        task_type = str(args.get("task_type")
                        or kwargs.get("task_type") or "")
        if not task_type:
            raise ValueError("enqueue needs params.task_type")
        cfg = scheduler_kwargs()
        job_id = sched.dispatch(
            task_type,
            payload=dict(args.get("payload") or {}),
            power_class=str(args.get("power_class") or "light"),
            priority=int(args.get("priority") or 0),
            subsystem=args.get("subsystem"),
            tier=str(args.get("tier") or "background"),
            mem_mb=float(args.get("mem_mb") or 0.0),
            cpu_pct=float(args.get("cpu_pct") or 0.0),
            constraints=dict(args.get("constraints") or {}),
            preemptible=bool(args.get("preemptible", True)),
            max_deferrals=int(args.get("max_deferrals")
                              if args.get("max_deferrals") is not None
                              else cfg["max_deferrals"]),
            deadline=(None if args.get("deadline") is None
                      else float(args["deadline"])))
        return {"ok": True, "job_id": job_id, "task_type": task_type}
    if action == "poll":
        tasks = sched.poll(
            str(args.get("worker") or kwargs.get("worker") or "devon"),
            batch=int(args.get("batch") or 5),
            force_heavy=bool(args.get("force_heavy", False)),
            force=bool(args.get("force", False)))
        return {"ok": True, "tasks": [t.to_dict() for t in tasks],
                "count": len(tasks)}
    if action == "complete":
        job_id = str(args.get("job_id") or kwargs.get("job_id") or "")
        if not job_id:
            raise ValueError("complete needs params.job_id")
        sched.complete(job_id, args.get("result"))
        return {"ok": True, "job_id": job_id, "completed": True}
    if action == "fail":
        job_id = str(args.get("job_id") or kwargs.get("job_id") or "")
        if not job_id:
            raise ValueError("fail needs params.job_id")
        sched.fail(job_id, str(args.get("error") or ""),
                   retry=bool(args.get("retry", True)))
        return {"ok": True, "job_id": job_id, "failed": True}
    if action == "deferred":
        power_class = args.get("power_class")
        waiting = sched.deferred_tasks(
            power_class if power_class in ("light", "medium", "heavy")
            else None)
        return {"ok": True, "tasks": waiting, "count": len(waiting)}
    # ledger
    return {"ok": True, "energy": sched.energy.summary(),
            "budgets": sched.budget_snapshot()}


def power_sync(action: str = "status", **kwargs: Any) -> dict[str, Any]:
    """Sync entry — the registry, the chat handler and the CLI call this."""
    try:
        return power(action, **kwargs)
    except Exception as exc:  # noqa: BLE001 - chat replies, never traces
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register(registry: Any) -> None:
    """Attach the power family to a registry."""
    @registry.register(
        "power",
        description=(
            "Battery/thermal-aware scheduling — the power monitor "
            "(degradation ladder) and the power-aware scheduler "
            "(light/medium/heavy classes, tier shedding, subsystem "
            "budgets, durable deferral, energy ledger). Actions: "
            "status=<live battery/thermal/degradation>; scheduler=<"
            "queue counts, deferred, budgets, energy, hint>; enqueue=<"
            "queue a power task, params=<{task_type, payload, "
            "power_class, tier, subsystem, priority, constraints, "
            "preemptible, max_deferrals, deadline}>>; poll=<claim "
            "tasks that may run now, params=<{worker, batch, "
            "force_heavy, force}>>; complete=<finish a claimed task, "
            "params=<{job_id, result}>>; fail=<fail a claimed task, "
            "params=<{job_id, error, retry}>>; deferred=<waiting "
            "tasks, params=<{power_class}>>; ledger=<energy ledger "
            "summary>; tick=<run one power tick now>. Heavy work "
            "genuinely waits for good power — the tick names what is "
            "waiting and why. (The /powerplan chat command and "
            "`nm power scheduler` CLI drive the same scheduler; "
            "`/power` itself is the owner-seal power mode.)"
        ),
        capability=Capability.SYS_CONFIG,
    )
    def power_tool(action: str = "status", worker: str = "",
                   task_type: str = "", job_id: str = "",
                   params: dict | None = None) -> dict[str, Any]:
        return power_sync(action, worker=worker, task_type=task_type,
                          job_id=job_id, params=params)


# -- Wave 132: composed query surface over the power organ ----------
_QUERY_ACTIONS = ("status", "home", "classes", "tiers", "constraints",
                  "scheduler", "deferred", "ledger", "enqueue", "poll",
                  "complete", "fail", "tick")
_QUERY_READS = ("status", "home", "classes", "tiers", "constraints",
                "scheduler", "deferred", "ledger")
_QUERY_SOURCE = ("Devon power organ (battery/thermal monitor + "
                 "power-aware scheduler, shared durable queue)")
_CLASS_NOTES = {
    "light": "always flows, even on low battery",
    "medium": "flows while degradation is mild",
    "heavy": "waits for good power / charging",
}
_TIER_NOTES = {
    "critical": "shed last under degradation",
    "important": "shed after bulk/background",
    "background": "default tier for queued work",
    "bulk": "shed first under degradation",
}
_CONSTRAINT_NOTES = {
    "requires_charging": "only claim while charging",
    "requires_battery_not_low": "only claim above low-battery line",
    "requires_idle": "only claim while host is idle",
}


def _qbad(msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "bad_input", "error": msg,
            "source": _QUERY_SOURCE}


def _qpage(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def power_query(action="status", *, params=None, power_class="",
                tier="", task_type="", job_id="", worker="",
                limit=20, offset=0):
    """Composed power surface: paged classes/tiers/constraints
    catalogue, live status/scheduler/deferred/ledger reads, and
    enqueue/poll/complete/fail/tick delegating to the organ
    exactly. Validation before any monitor/scheduler touch;
    provenance named; deferred tasks paged with known total."""
    from ..power.scheduler import (CONSTRAINT_KEYS, POWER_CLASSES,
                                   TASK_TIERS)
    action = str(action or "status").strip().lower()
    if action not in _QUERY_ACTIONS:
        return _qbad(f"unknown power action {action!r}")
    for name, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _qbad(f"{name} must be an integer")
    if limit < 1 or offset < 0:
        return _qbad("limit >= 1, offset >= 0")
    if params is not None and not isinstance(params, dict):
        return _qbad("params must be an object")
    args = dict(params or {})
    power_class = str(power_class or args.get("power_class")
                      or "").strip().lower()
    if power_class and power_class not in POWER_CLASSES:
        return _qbad(f"unknown power_class {power_class!r}")
    tier = str(tier or args.get("tier") or "").strip().lower()
    if tier and tier not in TASK_TIERS:
        return _qbad(f"unknown tier {tier!r}")
    task_type = str(task_type or args.get("task_type") or "").strip()
    job_id = str(job_id or args.get("job_id") or "").strip()
    worker = str(worker or args.get("worker") or "").strip()
    if action == "enqueue" and not task_type:
        return _qbad("power enqueue needs task_type")
    if action in ("complete", "fail") and not job_id:
        return _qbad(f"power {action} needs job_id")
    for name in ("batch", "priority", "max_deferrals"):
        if name in args and (isinstance(args[name], bool)
                             or not isinstance(args[name], int)):
            return _qbad(f"{name} must be an integer")
    if int(args.get("batch", 5)) < 1:
        return _qbad("batch >= 1")
    try:
        if action == "home":
            return {"ok": True, "action": action,
                    "actions": list(_QUERY_ACTIONS),
                    "reads": list(_QUERY_READS),
                    "classes": list(POWER_CLASSES),
                    "tiers": list(TASK_TIERS),
                    "constraints": list(CONSTRAINT_KEYS),
                    "config": power_config(),
                    "source": _QUERY_SOURCE,
                    "note": "heavy work waits for good power; "
                            "deferred names what waits and why"}
        if action in ("classes", "tiers", "constraints"):
            catalogues = {
                "classes": (POWER_CLASSES, _CLASS_NOTES),
                "tiers": (TASK_TIERS, _TIER_NOTES),
                "constraints": (CONSTRAINT_KEYS, _CONSTRAINT_NOTES),
            }
            names, notes = catalogues[action]
            rows = [{"name": n, "note": notes[n]} for n in names]
            page, meta = _qpage(rows, limit, offset)
            return {"ok": True, "action": action, action: page,
                    **meta, "source": _QUERY_SOURCE}
        if power_class:
            args["power_class"] = power_class
        if tier:
            args["tier"] = tier
        if task_type:
            args["task_type"] = task_type
        if job_id:
            args["job_id"] = job_id
        if worker:
            args["worker"] = worker
        out = power(action, params=args)
        if not isinstance(out, dict):
            return {"ok": False, "error_kind": "upstream",
                    "error": f"power {action} returned no result",
                    "source": _QUERY_SOURCE}
        if out.get("ok") is False:
            return {"ok": False, "error_kind": "upstream",
                    "error": str(out.get("error")
                                 or f"power {action} failed")[:400],
                    "source": _QUERY_SOURCE}
        result = {"ok": True, "action": action, **out,
                  "source": _QUERY_SOURCE}
        if action == "deferred":
            page, meta = _qpage(list(out.get("tasks") or []),
                                limit, offset)
            result["tasks"] = page
            result.update(meta)
        if action == "poll":
            result.setdefault("count", len(out.get("tasks") or []))
        return result
    except ValueError as exc:
        return _qbad(str(exc)[:400])
    except Exception as exc:  # noqa: BLE001 — named, never faked
        return {"ok": False, "error_kind": "upstream",
                "error": f"power {action} failed: {exc}"[:400],
                "source": _QUERY_SOURCE}


def format_power_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"power: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action == "home":
        return ("Power ready — classes light/medium/heavy, "
                "heavy waits for good power. "
                "Say 'power status' or 'what is deferred?'")
    if action in ("classes", "tiers", "constraints"):
        lines = [f"power {action} ({out.get('total', 0)})"]
        lines += [f"- {r['name']}: {r['note']}"
                  for r in out.get(action) or []]
        return "\n".join(lines)
    if action == "status":
        return (f"power {out.get('level') or out.get('state') or 'ok'}"
                f" — defer heavy: "
                f"{bool(out.get('should_defer_heavy'))}, "
                f"defer medium: "
                f"{bool(out.get('should_defer_medium'))}")
    if action == "deferred":
        lines = [f"deferred power tasks ({out.get('total', 0)})"]
        lines += [f"- {t.get('task_type') or t.get('job_id')}: "
                  f"{t.get('power_class') or ''} "
                  f"{t.get('reason') or ''}".rstrip()
                  for t in out.get("tasks") or []]
        return "\n".join(lines)
    if action == "enqueue":
        return f"queued {out.get('task_type')} as {out.get('job_id')}"
    if action == "poll":
        return f"claimed {out.get('count', 0)} power task(s)"
    if action in ("complete", "fail"):
        return f"power task {out.get('job_id')} {action}d"
    if action == "scheduler":
        return f"power scheduler: {out.get('summary') or 'running'}"
    if action == "ledger":
        return f"energy ledger: {out.get('energy') or {}}"
    return "power done"
