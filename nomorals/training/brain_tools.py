"""Training-run brain tools: Devon starts, inspects, promotes and cancels runs.

Census #18 (datasci + ta + training): the brain had data-side tools
only (``tools/traindata.py`` — ``train_mine`` / ``train_datasets`` /
``dataset_fetch`` / ``train_mix`` / ``train_checkpoints``) and the
autonomy tick ran continual / distill ticks; Devon herself could not
start, inspect, promote or cancel a training run — that was CLI +
``self_improvement.py`` only.  These tools close that gap by composing
the existing pieces — :mod:`nomorals.training.run_plan`,
:class:`~nomorals.training.registry.TrainingRegistry` and
:class:`~nomorals.self_improvement.SelfImprovementJob` — instead of
duplicating them.  Nothing here re-implements collection, curation,
the trainer, the gate or the drivers.

Safety (training runs are expensive — GPU hours or a cloud bill):

* ``train_plan`` is always a dry run: it resolves the dataset, the
  backend, the GPU, the conditioning and the caps and returns a
  ``ready`` / ``blockers`` verdict.  It never starts anything.
* ``train_start`` refuses without an explicit ``confirm=yes`` from the
  owner, and refuses again when the plan is not ready.  With
  confirmation it drives the same durable pipeline ``nm train --run``
  drives, in the foreground — a real run can take hours, and the tool
  says so in its return value instead of pretending otherwise.
  It never fakes a run: there is no simulated success path.
* ``train_promote`` never bypasses the promotion gate.  A run that
  failed the gate is rejected unless the registry's own approval
  override is satisfied (``gate_mode='approval'`` + named approver +
  reason + valid confirmation token); in the default ``strict`` mode
  a force-promotion is refused outright by the registry.
* ``train_cancel`` only cancels runs that are not being driven live.
  A ``running`` run is refused with an explanation — marking it
  failed while the driver is mid-step would race the driver — and
  the tool points at the driver instead.  Crashed runs are reaped
  with ``reap=true``.

No chat command is added here on purpose: ``/train`` in chat is the
fitness-plans command (``nomorals/social/chat/control.py``) and
hijacking it would break it.  If a chat surface is ever wanted, it
needs a distinct verb.

Registered by :mod:`nomorals.tools.trainruns` (thin re-export of
:func:`register` here — the tools registry loads modules by name).
"""
from __future__ import annotations

import dataclasses
from typing import Any

from ..core.errors import NotFound, ToolError, ValidationError
from ..core.logging_setup import get_logger
from ..core.policy import Capability
from .registry import PROMOTION_STAGES, RunStatus, TrainingRegistry
from .run_plan import backend_status, conditions_status, plan_run

_log = get_logger(__name__)

__all__ = [
    "cancel",
    "conditions",
    "demote",
    "plan",
    "promote",
    "register",
    "start",
    "status",
]

#: The only confirmation value ``train_start`` accepts.  Anything else
#: — including "yes please", "ok", "go" — is a refusal, so a casual
#: turn of phrase can never start a multi-hour GPU run.
CONFIRM_VALUE = "yes"


def _registry(context: Any) -> TrainingRegistry:
    db = getattr(context, "db", None)
    if db is None:
        raise ToolError("training tools need a database (no db on this context)")
    return TrainingRegistry(db)


def _get_run(context: Any, run: str) -> Any:
    run = (run or "").strip()
    if not run:
        raise ToolError("a run id or name is required (see train_status for recent runs)")
    try:
        return _registry(context).get(run)
    except NotFound:
        raise ToolError(f"no training run {run!r}") from None


def plan(context: Any, *, dataset: str = "", backend: str = "",
         base_model: str = "", name: str = "") -> dict[str, Any]:
    """Dry-run plan for one training run. Never starts anything."""
    return plan_run(context, dataset_id=dataset, backend=backend,
                    base_model=base_model, name=name)


def start(context: Any, *, dataset: str = "", backend: str = "",
          base_model: str = "", name: str = "", confirm: str = "") -> dict[str, Any]:
    """Start one real training run — only with explicit owner confirmation.

    Without ``confirm=yes`` this returns the plan with
    ``needs_confirmation: true`` and starts nothing.  With it, the
    durable collect → curate → train → evaluate → promote pipeline
    runs in the foreground (the same run ``nm train --run`` drives);
    a real run can take hours and the promotion gate can still refuse
    the result, so the cost is real even when nothing ships.
    """
    run_plan = plan_run(context, dataset_id=dataset, backend=backend,
                        base_model=base_model, name=name)
    if (confirm or "").strip().lower() != CONFIRM_VALUE:
        return {
            "ok": False,
            "needs_confirmation": True,
            "plan": run_plan,
            "confirm_hint": (
                "training runs are expensive (GPU hours or a cloud bill) "
                "and run for hours in the foreground — re-call train_start "
                "with confirm=yes only when the owner explicitly approved "
                "this exact plan"),
        }
    if not run_plan.get("ready"):
        return {"ok": False, "error": "plan not ready — fix the blockers first",
                "blockers": run_plan.get("blockers", []), "plan": run_plan}
    from ..self_improvement import SelfImprovementJob

    job = SelfImprovementJob(context)
    result = job.run(
        force=True,
        dataset_id=(dataset or "").strip(),
        backend=(backend or "").strip(),
        base_model=(base_model or "").strip(),
    )
    payload = dataclasses.asdict(result)
    payload["ok"] = result.status in ("done", "completed", "succeeded")
    payload["foreground_note"] = (
        "this call drove the pipeline in the foreground; a real run can "
        "take hours — for a fire-and-forget start use `nm train --run` "
        "from a shell or the scheduler instead")
    return payload


def status(context: Any, *, run: str = "", limit: str = "") -> dict[str, Any]:
    """Training status: policy verdict, run stats, backends, one run's detail.

    Without ``run``: the retraining-policy decision (due / not due +
    reasons), registry run stats, and honest backend + GPU status.
    With ``run`` (id or name): that run's full record, gate report and
    model card as well.
    """
    from ..agents.cognition import SelfImprovementStatus

    try:
        limit_i = max(1, min(200, int(limit or 5)))
    except ValueError:
        limit_i = 5
    registry = _registry(context)
    out: dict[str, Any] = {
        "policy": SelfImprovementStatus(context),
        "runs": registry.stats(),
        "backends": backend_status(context),
    }
    if (run or "").strip():
        found = _get_run(context, run)
        out["run"] = found.to_dict()
        out["run"]["gate_report"] = registry.gate_report(found)
        try:
            out["run"]["model_card"] = registry.model_card(found)
        except Exception as exc:  # noqa: BLE001 — a card failure must not hide the run
            out["run"]["model_card_error"] = f"{type(exc).__name__}: {exc}"
    else:
        out["recent"] = [r.to_dict() for r in registry.list(limit=limit_i)]
    return out


def promote(context: Any, *, run: str = "", stage: str = "full",
            approver: str = "", reason: str = "",
            confirmation_token: str = "", force: str = "false") -> dict[str, Any]:
    """Promote a completed run through the promotion gate.

    The gate is never bypassed: a run that was never evaluated is
    evaluated first (it needs numeric metrics — a run with none is
    refused); a run that failed the gate is rejected unless the
    registry's approval override is satisfied (named approver + reason
    + valid confirmation token, ``gate_mode='approval'``).  ``stage``
    is ``shadow`` (serves 0% — observation only), ``canary`` (partial
    traffic) or ``full`` (activated).
    """
    registry = _registry(context)
    found = _get_run(context, run)
    stage = (stage or "full").strip().lower()
    if stage not in PROMOTION_STAGES:
        raise ToolError(f"unknown promotion stage {stage!r} "
                        f"(valid: {', '.join(PROMOTION_STAGES)})")
    try:
        if found.gate_passed is None:
            if not any(isinstance(v, (int, float))
                       for v in (found.metrics or {}).values()):
                return {"ok": False, "run": found.to_dict(),
                        "error": "run was never evaluated and has no numeric "
                                 "metrics to evaluate — complete it first"}
            registry.evaluate(found)
        forced = str(force or "").strip().lower() in {"1", "true", "yes"}
        ok = registry.promote(
            found, force=forced, stage=stage,
            approver=(approver or "").strip(), reason=(reason or "").strip(),
            confirmation_token=(confirmation_token or "").strip())
    except (ValidationError, NotFound) as exc:
        return {"ok": False, "run": found.to_dict(),
                "error": f"{type(exc).__name__}: {exc}"}
    return {"ok": bool(ok), "run": registry.get(found.id).to_dict(),
            "gate_report": registry.gate_report(registry.get(found.id)),
            "stage": stage,
            "note": ("promoted" if ok else
                     "gate refused the run — it was marked rejected, not shipped")}


def cancel(context: Any, *, run: str = "", reap: str = "false") -> dict[str, Any]:
    """Cancel a training run that is not being driven live.

    Pending / awaiting-approval / done-but-unpromoted runs are marked
    failed ("cancelled by owner").  A ``running`` run is refused: the
    driver owns it, and marking it failed mid-step would race the
    driver — stop the driving process first.  With ``reap=true``,
    runs left ``running`` by a crashed process are reaped instead.
    """
    registry = _registry(context)
    if str(reap or "").strip().lower() in {"1", "true", "yes"}:
        count = registry.reap_interrupted()
        return {"ok": True, "reaped": count,
                "note": f"{count} interrupted run(s) marked failed"}
    found = _get_run(context, run)
    if found.status == RunStatus.RUNNING:
        return {"ok": False, "run": found.to_dict(),
                "error": "run is live — the driver owns it; stop the "
                         "driving process (`nm train --run` / the autonomy "
                         "tick) first, or use reap=true if the driver died"}
    if found.status in {RunStatus.PROMOTED, RunStatus.REJECTED, RunStatus.FAILED}:
        return {"ok": False, "run": found.to_dict(),
                "error": f"run is already terminal ({found.status}) — "
                         "nothing to cancel; use train_demote to roll back "
                         "a promotion"}
    registry.fail(found, error="cancelled by owner via train_cancel")
    return {"ok": True, "run": registry.get(found.id).to_dict(),
            "note": "run marked failed (cancelled by owner)"}


def demote(context: Any, *, run: str = "", reason: str = "") -> dict[str, Any]:
    """Roll back a promotion: reactivate the model the run displaced."""
    registry = _registry(context)
    found = _get_run(context, run)
    try:
        ok = registry.demote(found, reason=(reason or "").strip())
    except (ValidationError, NotFound) as exc:
        return {"ok": False, "run": found.to_dict(),
                "error": f"{type(exc).__name__}: {exc}"}
    return {"ok": bool(ok), "run": registry.get(found.id).to_dict()}


def conditions(context: Any, *, model: str = "", data_root: str = "") -> dict[str, Any]:
    """Conditioning readiness: parity + model spec + precompute-store check.

    ``model`` is a conditioning model name (``ltx_video``,
    ``cogvideox``, ``hunyuan_video``) or empty for all of them;
    ``data_root`` checks whether that root's precompute store still
    needs the (conditions, latents) pass.
    """
    return conditions_status(model=model, data_root=data_root)


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "train_plan",
        description=(
            "DRY-RUN plan for one model training run — resolves the dataset, "
            "backend, GPU, video-model conditioning and caps into a ready / "
            "blockers verdict. Never starts anything; always call this before "
            "train_start."
        ),
        capability=Capability.DB_READ,
        parameters={
            "dataset": "str (optional) — registered dataset id (else the policy's newest corpus)",
            "backend": "str (optional) — native | mlx | unsloth | axolotl | llama_factory (else configured)",
            "base_model": "str (optional) — HF base model id (required for non-native backends)",
            "name": "str (optional) — run name",
        },
    )
    def train_plan(*, dataset: str = "", backend: str = "",
                   base_model: str = "", name: str = "") -> dict[str, Any]:
        return plan(context, dataset=dataset, backend=backend,
                    base_model=base_model, name=name)

    @registry.register(
        "train_start",
        description=(
            "Start one REAL training run (collect -> curate -> train -> "
            "evaluate -> promote). EXPENSIVE: burns GPU hours and runs for "
            "hours in the foreground; the promotion gate can still refuse "
            "the result. Requires confirm=yes — without it, returns the "
            "dry-run plan and starts nothing. Never fakes a run."
        ),
        capability=Capability.TRAIN_RUN,
        parameters={
            "dataset": "str (optional) — registered dataset id",
            "backend": "str (optional) — native | mlx | unsloth | axolotl | llama_factory",
            "base_model": "str (optional) — HF base model id (required for non-native backends)",
            "name": "str (optional) — run name",
            "confirm": "str — must be exactly 'yes' (owner approval for this exact plan)",
        },
    )
    def train_start(*, dataset: str = "", backend: str = "",
                    base_model: str = "", name: str = "",
                    confirm: str = "") -> dict[str, Any]:
        return start(context, dataset=dataset, backend=backend,
                     base_model=base_model, name=name, confirm=confirm)

    @registry.register(
        "train_status",
        description=(
            "Training status: retraining-policy verdict, run stats, honest "
            "backend + GPU availability, and (with run=<id or name>) that "
            "run's full record, gate report and model card."
        ),
        capability=Capability.DB_READ,
        parameters={
            "run": "str (optional) — run id or name for full detail",
            "limit": "int (optional, 5) — recent runs listed without run=",
        },
    )
    def train_status(*, run: str = "", limit: str = "") -> dict[str, Any]:
        return status(context, run=run, limit=limit)

    @registry.register(
        "train_promote",
        description=(
            "Promote a completed training run through the promotion gate "
            "(shadow = serves 0%, canary = partial traffic, full = "
            "activated). The gate is never bypassed: a failed gate rejects "
            "unless the approval override is satisfied (approver + reason + "
            "valid confirmation token, gate_mode='approval')."
        ),
        capability=Capability.TRAIN_RUN,
        parameters={
            "run": "str — run id or name",
            "stage": "str (optional, full) — shadow | canary | full",
            "approver": "str (optional) — who approves a forced promotion",
            "reason": "str (optional) — why a forced promotion is justified",
            "confirmation_token": "str (optional) — approval confirmation token",
            "force": "bool (optional, false) — force-promote despite a failed gate (approval override only)",
        },
    )
    def train_promote(*, run: str = "", stage: str = "full",
                      approver: str = "", reason: str = "",
                      confirmation_token: str = "",
                      force: str = "false") -> dict[str, Any]:
        return promote(context, run=run, stage=stage, approver=approver,
                       reason=reason, confirmation_token=confirmation_token,
                       force=force)

    @registry.register(
        "train_cancel",
        description=(
            "Cancel a training run that is not being driven live "
            "(pending / awaiting-approval / done-but-unpromoted). A live "
            "running run is refused — stop its driver first; reap=true "
            "reaps runs left running by a crashed process."
        ),
        capability=Capability.TRAIN_RUN,
        parameters={
            "run": "str (optional) — run id or name",
            "reap": "bool (optional, false) — reap interrupted (crashed) runs instead",
        },
    )
    def train_cancel(*, run: str = "", reap: str = "false") -> dict[str, Any]:
        return cancel(context, run=run, reap=reap)

    @registry.register(
        "train_demote",
        description=(
            "Roll back a promotion: reactivate the model the run displaced. "
            "The run keeps its evaluation history."
        ),
        capability=Capability.TRAIN_RUN,
        parameters={
            "run": "str — run id or name",
            "reason": "str (optional) — why the promotion is rolled back",
        },
    )
    def train_demote(*, run: str = "", reason: str = "") -> dict[str, Any]:
        return demote(context, run=run, reason=reason)

    @registry.register(
        "train_conditions",
        description=(
            "Video-model conditioning readiness: runs the machine-checked "
            "conditioning parity suite, resolves the model spec, and (with "
            "data_root=) checks whether the (conditions, latents) "
            "precompute store still needs its pass. A failed parity case "
            "blocks video runs."
        ),
        capability=Capability.DB_READ,
        parameters={
            "model": "str (optional) — ltx_video | cogvideox | hunyuan_video (else all)",
            "data_root": "str (optional) — captioned-video dataset root to check the precompute store for",
        },
    )
    def train_conditions(*, model: str = "",
                         data_root: str = "") -> dict[str, Any]:
        return conditions(context, model=model, data_root=data_root)
