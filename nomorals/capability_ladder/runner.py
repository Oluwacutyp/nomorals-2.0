"""Ladder runner: baseline -> failure record -> changed strategy ->
rerun (same variant) -> rerun (fresh held-out variant), per mission,
in isolated tmp workdirs, with a JSON-able baseline report.

The report's capability numbers come only from independently verified
mission outcomes.  A department score may ride along as substrate
context with weight 0; the provider/deployment gates cap what may be
claimed.  Local deterministic slices prove the harness and give an
honest floor -- they are labelled ``local_slice_only`` until a live
provider probe and a deployment smoke pass say otherwise.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Mapping, Sequence

from .core import (
    SCHEMA,
    SUBSTRATE_SHARE,
    VERTICAL_SHARE,
    Attempt,
    FailureRecord,
    Ledger,
    deployment_smoke_gate,
    provider_gate,
    validate_claims,
)
from .evolution import record_run, velocity_report
from .live_proof import validate_live_proof
from .missions import PRODUCERS, STRATEGIES, STRATEGY_CHANGES
from .variants import HELDOUT_OFFSET, MISSIONS, VARIANT_BUILDERS
from .verifiers import VERIFIERS


def _attempt(mission: str, strategy: str, seed: int, root: Path,
             tag: str) -> Attempt:
    spec = VARIANT_BUILDERS[mission](seed)
    work = root / mission / tag
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    ledger = Ledger()
    artifacts = PRODUCERS[mission](spec, work, ledger, strategy)
    criteria, categories, notes = VERIFIERS[mission](spec, work, ledger)
    ledger.finish()
    return Attempt(mission=mission, strategy=strategy, variant_seed=seed,
                   criteria=criteria, ledger=ledger,
                   failure_categories=categories, artifacts=artifacts,
                   notes=notes)


def run_mission(mission: str, seed: int, root: Path) -> dict[str, Any]:
    v1, v2 = STRATEGIES[mission]
    before = _attempt(mission, v1, seed, root, "before")
    failure = FailureRecord(
        mission=mission, score_before=before.score,
        categories=before.failure_categories,
        strategy_before=v1, strategy_after=v2,
        change=STRATEGY_CHANGES[mission])
    after_same = _attempt(mission, v2, seed, root, "after_same_variant")
    after_held = _attempt(mission, v2, seed + HELDOUT_OFFSET, root,
                          "after_heldout_variant")
    return {
        "mission": mission,
        "acceptance": "independent verifier, held-out seeded cases; "
                      "producer never sees acceptance data",
        "before": before.to_dict(),
        "failure_record": failure.to_dict(),
        "after_same_variant": after_same.to_dict(),
        "after_heldout_variant": after_held.to_dict(),
        "learning_delta": round(after_held.score - before.score, 4),
        "generalization_gap": round(after_same.score - after_held.score, 4),
        "unsupervised": all(a.ledger.unsupervised
                            for a in (before, after_same, after_held)),
        "passed_heldout": after_held.passed,
    }


def run_ladder(seed: int = 17, root: Path | None = None,
               missions: Sequence[str] = MISSIONS,
               department_score: float | None = None,
               provider_probe: Mapping[str, Any] | None = None,
               live_proof_records: Any = None,
               repo_root: Path | None = None,
               keep_root: bool = False,
               history_state_dir: Path | str | None = None,
               stale_assumptions: int | None = None,
               adoption_lags_days: Sequence[float] | None = None,
               recorded_at: float | None = None,
               evolution_window_days: float = 14.0) -> dict[str, Any]:
    """Execute the ladder end-to-end and return the baseline report.

    When ``history_state_dir`` is passed in, the run is appended to
    the durable evolution ledger there (append-only JSONL under the
    NM_HOME state dir) and the report gains an ``evolution`` section
    with the velocity verdict.  Default ``None`` records nothing --
    measuring must not silently write state.  Velocity never raises
    the claim ceiling."""
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError("seed must be an integer (0 honoured)")
    if isinstance(missions, (str, bytes)) or not isinstance(
            missions, Sequence) or not missions or any(
            not isinstance(m, str) for m in missions):
        raise TypeError("missions must be a non-empty sequence of "
                        "mission names (a bare string is never "
                        "char-split)")
    unknown_missions = [m for m in missions if m not in MISSIONS]
    if unknown_missions:
        raise ValueError(f"unknown missions: {unknown_missions}")
    if department_score is not None and (
            isinstance(department_score, bool)
            or not isinstance(department_score, (int, float))):
        raise TypeError("department_score must be a number "
                        "(0 honoured, weight 0)")
    if not isinstance(keep_root, bool):
        raise TypeError("keep_root must be a boolean")
    own_root = root is None
    root = Path(root) if root else Path(
        tempfile.mkdtemp(prefix="capability-ladder-"))
    root.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    try:
        results = [run_mission(m, seed, root) for m in missions]
        live_proof = validate_live_proof(live_proof_records)
        provider = provider_gate(provider_probe)
        if provider["status"] != "verified_live" and \
                live_proof["kinds"]["provider"]["verified"]:
            rec = next(r for r in live_proof["kinds"]["provider"]["records"]
                       if r["valid"])
            provider = {**provider, "status": "verified_live",
                        "provider": rec.get("provider"),
                        "model": rec.get("model"),
                        "claim_ceiling": live_proof["claim_ceiling"],
                        "reason": "fresh live provider probe record "
                                  "(live-proof harness)"}
        elif provider["status"] == "verified_live" and not \
                live_proof_records:
            # A legacy provider-only probe verifies the provider, not
            # live capability: deployment+surface proof still owed.
            # No evidence hash is invented for the legacy probe: it
            # raises the ceiling to provider_verified only, and the
            # missing deployment/surface proof stays owed.
            live_proof = validate_live_proof(None)
            live_proof["claim_ceiling"] = "provider_verified"
            live_proof["verified_kinds"] = ["provider"]
            live_proof["missing_kinds"] = ["deployment", "surface"]
            live_proof["owed"] = [o for o in live_proof["owed"]
                                  if "provider" not in o]
            live_proof["note"] += (" Legacy provider probe counted as "
                                   "provider proof only; supply full "
                                   "live-proof records (with evidence "
                                   "hashes) for a higher ceiling.")
        smoke = deployment_smoke_gate(root / "_smoke", repo_root=repo_root)
        before_mean = round(
            sum(r["before"]["score"] for r in results) / len(results), 4)
        held_mean = round(
            sum(r["after_heldout_variant"]["score"] for r in results)
            / len(results), 4)
        totals = {
            "wall_s": round(time.perf_counter() - started, 4),
            "tool_calls": sum(r[k]["ledger"]["tool_calls"] for r in results
                              for k in ("before", "after_same_variant",
                                        "after_heldout_variant")),
            "subprocess_calls": sum(
                r[k]["ledger"]["subprocess_calls"] for r in results
                for k in ("before", "after_same_variant",
                          "after_heldout_variant")),
            "tokens": 0,
            "est_usd": 0.0,
            "human_interventions": sum(
                r[k]["ledger"]["human_interventions"] for r in results
                for k in ("before", "after_same_variant",
                          "after_heldout_variant")),
        }
        owed = list(live_proof["owed"])
        if smoke["status"] != "pass":
            owed.append("deployment smoke gate must pass in the target "
                        "deployment, not just this checkout")
        if "surface" in live_proof["missing_kinds"]:
            owed.append("live multi-group proof on real Telegram/WhatsApp "
                        "rooms (simulated rooms here prove isolation "
                        "logic, not platform behaviour)")
        owed.append("long-horizon proof over real elapsed time with a "
                    "real process kill on the deployment host")
        report: dict[str, Any] = {
            "schema": SCHEMA,
            "seed": seed,
            "generated_at": time.time(),
            "allocation_policy": {
                "vertical_capability_slices": VERTICAL_SHARE,
                "substrate": SUBSTRATE_SHARE,
                "note": "department scores are substrate foundation only; "
                        "they are not AGI and never substitute for "
                        "capability proof",
            },
            "substrate_context": {
                "department_score": department_score,
                "weight_in_capability": 0,
            },
            "missions": results,
            "baseline": {
                "before_mean_score": before_mean,
                "after_heldout_mean_score": held_mean,
                "learning_delta_mean": round(held_mean - before_mean, 4),
                "missions_passed_heldout": sum(
                    1 for r in results if r["passed_heldout"]),
                "missions_total": len(results),
                "unsupervised_all": totals["human_interventions"] == 0,
                "claim_level": (live_proof["claim_ceiling"]
                                if smoke["status"] == "pass"
                                else "local_slice_only"),
                "claim_note": "scores are independently verified local "
                              "vertical slices; capability beyond that "
                              "requires the owed live gates",
            },
            "gates": {"provider": provider, "deployment_smoke": smoke,
                      "live_proof": live_proof},
            "totals": totals,
            "owed_live_gates": owed,
            "work_root": str(root) if keep_root else None,
        }
        validate_claims(report)
        if history_state_dir is not None:
            entry = record_run(
                report, state_dir=history_state_dir,
                recorded_at=recorded_at,
                stale_assumptions=stale_assumptions,
                adoption_lags_days=adoption_lags_days)
            report["evolution"] = {
                "recorded": {k: entry[k] for k in (
                    "recorded_at", "capability_score", "missions_total",
                    "missions_passed_heldout", "claim_level",
                    "entry_sha256", "ledger_path")},
                "velocity": velocity_report(
                    history_state_dir,
                    now=recorded_at,
                    window_days=evolution_window_days),
            }
            validate_claims(report)
        return report
    finally:
        if own_root and not keep_root:
            shutil.rmtree(root, ignore_errors=True)


def write_report(report: Mapping[str, Any], out: Path) -> Path:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return out
