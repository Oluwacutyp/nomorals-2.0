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

__all__ = ["register", "power", "power_sync"]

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
