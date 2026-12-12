"""L3 — training run planning: the honest dry-run before any real run.

Census #18 (datasci + ta + training): Devon could not start, inspect,
or promote a training run from the brain — that was CLI +
``self_improvement.py`` only — and ``nm train --run`` started a run
with no dry-run at all.  This module is the plan step both surfaces
share:

* :func:`plan_run` — resolve the dataset, the backend, the GPU, the
  conditioning (for video models) and the caps into one ``ready`` /
  ``blockers`` / ``warnings`` verdict.  It never starts anything.
* :func:`backend_status` — honest per-backend availability plus the
  machine GPU probe (``nomorals.core.gpu``), so "unsloth is missing"
  names the fix instead of failing mid-run.
* :func:`conditions_status` — the conditioning wiring: the parity
  TOML actually runs (``training/conditioning-parity.toml``), the
  model spec resolves, and a data root's precompute store is checked
  for completeness.  This is what makes
  ``nomorals/training/conditioning`` a live path instead of a
  re-exported package with no production caller: every video-model
  run plan runs it, and ``train_conditions`` / ``nm train
  --conditions`` expose it directly.

A plan is a *prediction*, not a promise: a backend can go missing
between plan and run, and a run can still fail.  What the plan
guarantees is that nothing it *could* check up front was skipped —
and that a real run is never started by accident (starting is
``train_start`` / ``nm train --run``, both of which require an
explicit owner confirmation for real runs).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.errors import NotFound
from ..core.logging_setup import get_logger
from .backends import available_backends, get_backend
from .caps import caps_snapshot

_log = get_logger(__name__)

__all__ = [
    "backend_status",
    "conditions_status",
    "plan_run",
]

#: Video-model names the conditioning package knows (``CONDITION_SPECS``).
#: A run whose base model names one of these gets a conditioning check
#: in its plan — video LoRA training without precomputed conditions is
#: a run that burns GPU hours and then fails at the data loader.
VIDEO_MODEL_NAMES = ("cogvideox", "hunyuan_video", "ltx_video")

#: What a real (non-native, non-quick) training run costs, in the words
#: the owner sees before confirming.  Training runs are expensive —
#: free-tier GPU hours, or a cloud bill — so the plan says so plainly
#: instead of burying it in a doc.
COST_WARNING = (
    "a real training run burns GPU time (free-tier hours on Colab/Kaggle, "
    "or a cloud bill on a paid box) and can take hours; the promotion gate "
    "still has to pass before anything ships, so a run can cost hours and "
    "promote nothing"
)


def _settings_training(context: Any) -> Any:
    settings = getattr(context, "settings", None)
    return getattr(settings, "training", None) if settings else None


def _configured_backend(context: Any) -> str:
    training = _settings_training(context)
    return str(getattr(training, "backend", "") or "native").strip().lower() or "native"


def backend_status(context: Any | None = None) -> dict[str, Any]:
    """Honest backend + GPU status: what can run on THIS machine.

    ``{backends: [{name, available, reason, fix}], gpu: {...},
    configured: <name>}``.  A missing backend names its fix (the
    ``available()`` reason already carries the install hint); the GPU
    probe is ``core.gpu.detect_gpu`` and never raises.
    """
    rows = available_backends()
    configured = _configured_backend(context) if context is not None else "native"
    gpu: dict[str, Any] = {"has_gpu": False, "path": "cpu", "detail": "not probed"}
    try:
        from ..core.gpu import detect_gpu

        gpu = detect_gpu().to_dict()
    except Exception as exc:  # noqa: BLE001 — a failed probe is a status, not a crash
        gpu = {"has_gpu": False, "path": "cpu",
               "detail": f"GPU probe failed: {type(exc).__name__}: {exc}"}
    return {"configured": configured, "backends": rows, "gpu": gpu}


def _video_model_for(base_model: str) -> str:
    """The conditioning model name for a base model id, or ``""``."""
    base = (base_model or "").strip().lower()
    if not base:
        return ""
    for name in VIDEO_MODEL_NAMES:
        if name in base:
            return name
    return ""


def conditions_status(*, model: str = "", data_root: str = "") -> dict[str, Any]:
    """Conditioning readiness: parity + spec + precompute-store check.

    * ``model`` — a conditioning model name (``ltx_video``,
      ``cogvideox``, ``hunyuan_video``) or a base-model id containing
      one; empty lists every known model.
    * ``data_root`` — a captioned-video dataset root; when given, the
      expected precompute store (``<root>/<model>_<id>_precomputed/``)
      is checked with ``should_perform_precomputation``.

    The parity runner EXECUTES the TOML cases against the real
    package (``training/conditioning-parity.toml``) — parity is
    measured, never asserted.  A failed parity case is a blocker for
    any video run, not a warning.
    """
    from .conditioning import CONDITION_SPECS
    from .conditioning.encoders import get_condition_spec
    from .conditioning.parity import run_parity
    from .conditioning.precomputed import (
        precomputation_dir_name,
        should_perform_precomputation,
    )

    out: dict[str, Any] = {"ok": True, "models": {}, "parity": {}, "store": {}}
    names = [model] if model else sorted(CONDITION_SPECS)
    for name in names:
        try:
            spec = get_condition_spec(name)
        except Exception as exc:  # noqa: BLE001 — unknown model is a status
            out["models"][name] = {"known": False, "error": str(exc)}
            out["ok"] = False
            continue
        entry: dict[str, Any] = {
            "known": True,
            "model_id": spec.model_id,
            "text_encoder": spec.text_encoder,
            "max_sequence_length": spec.max_sequence_length,
            "condition_keys": list(spec.condition_keys),
            "devon_runs": spec.devon_runs,
        }
        if data_root:
            store_dir = (Path(data_root)
                         / precomputation_dir_name(name, spec.model_id))
            try:
                needed = should_perform_precomputation(store_dir)
            except Exception as exc:  # noqa: BLE001 — store check failure is a status
                needed, entry["store_error"] = None, str(exc)
            entry["store_dir"] = str(store_dir)
            entry["precompute_needed"] = needed
            out["store"][name] = {
                "dir": str(store_dir),
                "precompute_needed": needed,
            }
        out["models"][name] = entry
    try:
        parity = run_parity()
    except Exception as exc:  # noqa: BLE001 — parity failure is a status
        out["parity"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        out["ok"] = False
        return out
    out["parity"] = {
        "passed": parity.get("passed", 0),
        "failed": parity.get("failed", 0),
        "cases": parity.get("cases", []),
    }
    if parity.get("failed"):
        out["ok"] = False
        out["parity_failures"] = [
            c for c in parity.get("cases", []) if not c.get("passed", True)
        ]
    return out


def plan_run(context: Any, *, dataset_id: str = "", backend: str = "",
             base_model: str = "", name: str = "") -> dict[str, Any]:
    """Dry-run plan for one training run. Never starts anything.

    Resolves, in order: the dataset (explicit id, else the policy's
    data-availability verdict), the backend (explicit, else configured,
    else ``native`` — unknown names and missing engines are blockers),
    the base model (required for every non-native backend), the GPU
    (a non-native backend with no GPU is a blocker), the conditioning
    (video models get the parity + spec check), and the caps snapshot.

    Returns ``{ready, blockers, warnings, dataset, backend, base_model,
    gpu, conditioning, caps, cost_warning}``.  ``ready`` is True only
    when there are no blockers; warnings never block, they inform.
    """
    from .dataset import DatasetRegistry

    blockers: list[str] = []
    warnings: list[str] = []
    plan: dict[str, Any] = {
        "ready": False, "blockers": blockers, "warnings": warnings,
        "name": (name or "").strip() or "planned-run",
        "cost_warning": COST_WARNING,
        "caps": caps_snapshot(),
    }

    db = getattr(context, "db", None)
    if db is None:
        blockers.append("no database available — cannot resolve datasets or record the run")
        plan["dataset"] = None
    else:
        dataset_info: dict[str, Any] | None = None
        if (dataset_id or "").strip():
            try:
                ds = DatasetRegistry(db).get(dataset_id.strip())
                rows = int(getattr(ds, "rows", 0) or 0)
                dataset_info = {
                    "id": ds.id, "name": ds.name, "kind": getattr(ds, "kind", ""),
                    "rows": rows, "path": getattr(ds, "path", ""),
                }
                if not rows:
                    blockers.append(
                        f"dataset {dataset_id!r} is registered but has 0 rows")
            except NotFound:
                blockers.append(f"no dataset {dataset_id!r} — export one "
                                "with `nm train --export-telegram` or fetch "
                                "one with `dataset_fetch` first")
            except Exception as exc:  # noqa: BLE001 — a bad registry read is a blocker
                blockers.append(f"dataset lookup failed: {type(exc).__name__}: {exc}")
        else:
            # No explicit dataset: the retraining policy says whether
            # there is anything to train on at all.
            try:
                from ..self_improvement import SelfImprovementJob

                decision = SelfImprovementJob(context).status()["decision"]
                dataset_info = {
                    "id": "", "name": "(policy: newest collected corpus)",
                    "kind": "", "rows": 0, "path": "",
                    "data_available": bool(decision.get("data_available")),
                    "reasons": decision.get("reasons", []),
                }
                if not decision.get("data_available"):
                    blockers.append(
                        "no training data available — "
                        + "; ".join(str(r) for r in decision.get("reasons", [])
                                    or ["collect or export a dataset first"]))
            except Exception as exc:  # noqa: BLE001 — policy failure is a blocker
                blockers.append(f"policy check failed: {type(exc).__name__}: {exc}")
        plan["dataset"] = dataset_info

    backend_name = (backend or "").strip().lower() or _configured_backend(context)
    plan["backend"] = backend_name
    try:
        get_backend(backend_name)
    except ValueError as exc:
        blockers.append(str(exc))
        plan["backend_available"] = False
    else:
        status = backend_status(context)
        plan["backends"] = status["backends"]
        plan["gpu"] = status["gpu"]
        row = next((r for r in status["backends"] if r["name"] == backend_name), None)
        plan["backend_available"] = bool(row and row["available"])
        plan["backend_reason"] = (row or {}).get("reason", "")
        if not plan["backend_available"]:
            blockers.append(
                f"backend {backend_name!r} is not available on this machine: "
                f"{plan['backend_reason']}")
        elif backend_name != "native" and not status["gpu"]["has_gpu"]:
            blockers.append(
                f"backend {backend_name!r} needs a GPU and this machine has "
                f"none ({status['gpu'].get('detail') or 'no GPU detected'}) — "
                "run on Colab/Kaggle, or use the native backend")
        if backend_name != "native" and not (base_model or "").strip():
            blockers.append(
                f"backend {backend_name!r} needs a base model "
                "(--base-model <HF id>, e.g. a Qwen or Llama instruct id)")
        if backend_name == "native":
            warnings.append(
                "native backend: pure-Python MLP, phone-sized — fine for "
                "the quick demo, not a production finetune")

    base = (base_model or "").strip()
    plan["base_model"] = base
    video_model = _video_model_for(base)
    if video_model:
        conditioning = conditions_status(model=video_model)
        plan["conditioning"] = conditioning
        if not conditioning.get("ok"):
            blockers.append(
                f"conditioning check failed for video model {video_model!r} — "
                "see plan.conditioning (parity failures block video runs)")
        else:
            warnings.append(
                f"video model {video_model!r}: conditioning parity passed "
                f"({conditioning['parity'].get('passed')} cases); precompute "
                "the (conditions, latents) store before the LoRA run "
                "(`nm train --prepare-conditions`)")
    elif base:
        plan["conditioning"] = {"ok": True, "note": "not a video model — no conditioning check"}

    if not blockers:
        plan["ready"] = True
    else:
        warnings.append(COST_WARNING)
    return plan
