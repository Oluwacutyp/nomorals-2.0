"""Daily ladder wiring on the canonical scheduler (wave 22).

Wave 21 built the daily job *spec* and a dry-run installer; nothing
ever registered it, so the velocity ledger only moved when a human
remembered to run the ladder -- a static system with extra steps.
This module is the code-side wiring:

* :func:`ensure_daily_ladder_job` registers the daily run on the
  canonical agent scheduler (``schedule_jobs``, ``ensure_job``
  upsert by name -- owner edits/disable state survive reboots),
  refusing non-canonical schedulers honestly instead of registering
  a job on a store nothing fires.
* :func:`register_daily_tick_tool` binds the ``__capability_ladder_tick__``
  tool the job payload calls.
* :func:`run_daily_tick` is what fires: code-side tech-radar
  producers first (fresh stale-assumption / adoption-lag inputs,
  local only), then the ladder with history recording (velocity
  ledger append), then failure-learning on regression -- a named
  record with the regressed missions, failure categories and the
  strategy change required before any learning delta is claimed.
  A velocity alert returns ``ok: False`` so the scheduler surfaces
  it; silence is not evolution.

Owner sovereignty: a ``DISABLED`` marker in the state dir pauses the
daily run; ``owner_override=True`` runs anyway (and is recorded).
``unlimited=True`` lifts the producer budget and runs every mission.
No provider calls anywhere here -- missions are the labelled local
slices until live proof says otherwise; tests inject a scripted
runner, labelled as such in the report.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

from .evolution import default_state_dir, load_history
from .schedule import DEFAULT_HOUR, DEFAULT_MINUTE, daily_run

__all__ = [
    "DAILY_JOB", "TICK_TOOL", "DISABLED_MARKER",
    "FAILURE_LEARNING_FILENAME", "ensure_daily_ladder_job",
    "register_daily_tick_tool", "ensure_daily_ladder",
    "run_daily_tick",
]

DAILY_JOB = "capability ladder (daily)"
TICK_TOOL = "__capability_ladder_tick__"
DISABLED_MARKER = "DISABLED"
FAILURE_LEARNING_FILENAME = "failure_learning.jsonl"


# --------------------------------------------------------- registrar

def ensure_daily_ladder_job(scheduler: Any, *,
                            hour: int = DEFAULT_HOUR,
                            minute: int = DEFAULT_MINUTE,
                            ) -> dict[str, Any]:
    """Register the daily ladder run on the canonical scheduler.

    Idempotent by name via ``ensure_job`` upsert.  Routine (silent on
    success, failures surface), heavy (missions + producer scan defer
    under pressure, never drop), skip-on-overlap (two daily runs must
    never record history concurrently), 30-minute wall.
    """
    from nomorals.scheduler.ensure import (ensure_job,
                                           is_canonical_scheduler)
    if not is_canonical_scheduler(scheduler):
        return {"name": DAILY_JOB, "scheduled": False,
                "already_scheduled": False,
                "error": "non-canonical scheduler refused -- the daily "
                         "ladder job lives on the canonical agent "
                         "scheduler (schedule_jobs)"}
    job = ensure_job(
        scheduler, DAILY_JOB, f"cron {minute} {hour} * * *", "tool",
        {"tool": TICK_TOOL, "args": {}},
        routine=True, heavy=True, overlap_policy="skip",
        run_timeout_s=1800.0)
    return {"name": DAILY_JOB,
            "scheduled": job.get("status") == "created",
            "already_scheduled": job.get("status") != "created",
            "status": job.get("status"), "job_id": job.get("id")}


def register_daily_tick_tool(registry: Any, **defaults: Any) -> str:
    """Bind ``__capability_ladder_tick__`` on a tool registry
    (duck-typed ``register(name, description=, capability=,
    result_protocol=)`` decorator, same shape as the backup tick)."""
    capability = "sys.capability_ladder"
    register_extension = getattr(registry, "register_capability_extension",
                                 None)
    if callable(register_extension):
        try:
            register_extension(capability)
        except Exception:  # noqa: BLE001 - fall back to a core cap
            capability = "sys.config"

    @registry.register(
        TICK_TOOL,
        description="Run the daily capability ladder: code-side "
                    "tech-radar producers, ladder missions with "
                    "velocity-ledger recording, failure-learning on "
                    "regression. Scheduler-internal; runs daily. "
                    "Routine and silent on success -- a velocity "
                    "alert is a failed run, surfaced, never swallowed.",
        capability=capability,
        result_protocol="dict_ok",
    )
    def _capability_ladder_tick(**overrides: Any) -> dict[str, Any]:
        merged = {**defaults, **overrides}
        try:
            return run_daily_tick(**merged)
        except Exception as exc:  # one bad tick never kills the job
            return {"ok": False,
                    "error": f"capability ladder tick failed: {exc!r}"}

    return TICK_TOOL


def ensure_daily_ladder(scheduler: Any, registry: Any = None,
                        **kw: Any) -> dict[str, Any]:
    """Boot wiring in one call: tick tool (when a registry is given)
    + canonical daily job.  Returns both outcomes; failures are
    reported in the dict, never raised into boot."""
    out: dict[str, Any] = {"tool": None, "job": None, "errors": []}
    if registry is not None:
        try:
            out["tool"] = register_daily_tick_tool(registry)
        except Exception as exc:  # noqa: BLE001 - boot best-effort
            out["errors"].append(f"tick tool: {exc!r}")
    try:
        out["job"] = ensure_daily_ladder_job(scheduler, **kw)
    except Exception as exc:  # noqa: BLE001 - boot best-effort
        out["errors"].append(f"daily job: {exc!r}")
    return out


# ------------------------------------------------------------ the tick

def _append_failure_learning(state: Path,
                             record: Mapping[str, Any]) -> Path:
    state.mkdir(parents=True, exist_ok=True)
    path = state / FAILURE_LEARNING_FILENAME
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(dict(record), default=str) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    return path


def _regressed_missions(previous: Optional[Mapping[str, Any]],
                        payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    if not previous:
        return []
    prev_scores = previous.get("mission_scores") or {}
    out = []
    for failure in payload.get("mission_failures") or []:
        name = failure.get("mission")
        if name in prev_scores and \
                float(failure.get("score", 0.0)) < float(prev_scores[name]):
            out.append({"mission": name,
                        "previous_score": float(prev_scores[name]),
                        "score": float(failure["score"])})
    return out


def run_daily_tick(*, seed: int = 17,
                   state_dir: Optional[Path | str] = None,
                   nm_home: Optional[Path | str] = None,
                   repo_root: Optional[Path | str] = None,
                   missions: Optional[Sequence[str]] = None,
                   owner_override: bool = False,
                   unlimited: bool = False,
                   run_producers_first: bool = True,
                   producer_budget: Optional[int] = 200,
                   recorded_at: Optional[float] = None,
                   daily_runner: Optional[Callable[..., Any]] = None,
                   producer_runner: Optional[Callable[..., Any]] = None,
                   ) -> dict[str, Any]:
    """One daily firing, end to end.

    Producers (local, no network) refresh the tech-radar inputs the
    velocity verdict consumes; ``daily_run`` executes the ladder and
    appends to the velocity ledger; regression/alert writes a
    failure-learning record.  ``daily_runner``/``producer_runner``
    are injectable seams for tests -- scripted runs are labelled
    ``provenance: scripted`` and never passed off as real.
    """
    state = Path(state_dir) if state_dir else default_state_dir(nm_home)
    now = recorded_at if recorded_at is not None else time.time()
    scripted = daily_runner is not None or producer_runner is not None
    report: dict[str, Any] = {
        "ok": False, "ran_at": now, "state_dir": str(state),
        "provenance": "scripted" if scripted else "local_slice",
        "owner_override": owner_override, "unlimited": unlimited,
        "producers": None, "failure_learning": None,
    }
    if (state / DISABLED_MARKER).exists() and not owner_override:
        report.update(ok=True, skipped="disabled_marker",
                      note="daily ladder paused by DISABLED marker; "
                           "owner_override=True runs anyway")
        return report

    if run_producers_first:
        try:
            if producer_runner is not None:
                produced = producer_runner()
            else:
                from nomorals.tech_radar import run_local_producers
                produced = run_local_producers(
                    repo_root=repo_root, nm_home=nm_home,
                    budget=None if (unlimited or owner_override)
                    else producer_budget,
                    owner_override=owner_override)
            if produced.get("state_dir"):
                report["_tech_radar_json"] = str(
                    Path(produced["state_dir"]) / "inputs.json")
            report["producers"] = {
                "emitted": produced.get("emitted"),
                "new": produced.get("new"),
                "duplicates": produced.get("duplicates"),
                "errors": produced.get("errors"),
                "ladder_inputs": produced.get("ladder_inputs"),
            }
        except Exception as exc:  # producers never block the ladder;
            # absence is recorded, inputs stay honestly absent
            report["producers"] = {"error": repr(exc)}

    history = load_history(state)
    previous = history["entries"][-1] if history["entries"] else None

    runner = daily_runner or daily_run
    payload, exit_code = runner(
        seed=seed, state_dir=state,
        tech_radar_json=report.pop("_tech_radar_json", None),
        missions=None if unlimited else missions,
        repo_root=repo_root, recorded_at=recorded_at)
    velocity = payload.get("velocity") or {}
    regressed = _regressed_missions(previous, payload)
    report.update(
        ok=exit_code == 0, exit_code=exit_code,
        alert=bool(payload.get("alert")),
        alert_reasons=payload.get("alert_reasons") or [],
        baseline=payload.get("baseline"),
        velocity_verdict=velocity.get("verdict"),
        tech_radar_inputs=payload.get("tech_radar_inputs"),
        claim_level=payload.get("claim_level"),
        regressed_missions=regressed)

    if exit_code != 0 or regressed:
        record = {
            "at": now,
            "kind": "failure_learning",
            "velocity_verdict": velocity.get("verdict"),
            "alert_reasons": report["alert_reasons"],
            "regressed_missions": regressed,
            "mission_failures": payload.get("mission_failures") or [],
            "required_strategy_change":
                "name the causal failure categories, change strategy, "
                "and re-prove on a fresh held-out variant before any "
                "learning delta is claimed -- a repeated identical "
                "run is not learning",
            "owner_override": owner_override,
            "provenance": report["provenance"],
        }
        path = _append_failure_learning(state, record)
        report["failure_learning"] = {**record, "path": str(path)}
    return report
