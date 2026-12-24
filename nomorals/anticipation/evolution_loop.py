"""Self-evolution wiring (wave 37): the loop actually loops.

Wave 36 built the organs -- generated curriculum, the six-check
change gate with rehearsed rollback, evolution velocity as a
vector -- and named the integrator seams: *runtime feeding real
ladder entries + foresight scores into velocity, and routing
self-proposed changes through the gate before apply.*  This
module is that wiring, as one standalone department:

* **Gate before apply, always.**  :meth:`EvolutionLoop.apply_change`
  is the only door: a self-proposed change is evaluated, the
  verdict is journalled *before* any effect, ``hold`` applies
  nothing and names the remediation (Devon iterates, she is not
  caged), ``approve``/``approve_canary``/owner-override apply
  through the journal so undo is exact, and a failing invariant
  probe after apply rolls the state back to the byte-identical
  prior snapshot and journals that too.
* **Canary is executed, not planned.**  Wide changes stage over
  the tenant list by fraction; each stage runs the caller's
  health probe, and an abort trigger rolls every already-flipped
  tenant back -- partial rollout never reads as success.
* **Velocity is fed.**  Ladder entries + foresight scores flow
  into the injected velocity reporter (the tech-radar organ,
  bound by the integrator -- same layer, so the port is injected,
  never imported upward).  A ``static_regression`` /
  ``evolving_but_decaying`` verdict is not decoration: it
  schedules the next curriculum cycle and names why.
* **Weaknesses propose changes.**  A curriculum cycle's
  ``next_weaknesses`` become a concrete ``SelfProposedChange``
  (discriminative teaching patch, guards, probes, held-out
  evidence from the cycle itself) that must clear the same gate
  as any other self-proposal.  Devon proposes; the gate decides;
  the journal remembers.
* **Foresight history is kept.**  Every cycle records its
  held-out top-10/recall as a dated sample, so velocity's
  foresight slope has real points instead of a single claim.

State is an injected mutable mapping (config/flags/routes in
production, a dict in tests).  Nothing here sends, spends, or
touches a network; probes and the velocity reporter are ports.
"""
from __future__ import annotations

import copy
import hashlib
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional, Sequence

from .engine import AnticipationEngine
from .self_evolution import (SelfProposedChange, curriculum_cycle,
                             evaluate_change)

__all__ = ["EvolutionLoop", "JournalEntry", "bind_evolution_loop",
           "propose_teaching_change"]


@dataclass
class JournalEntry:
    seq: int
    at: float
    kind: str            # verdict|apply|rollback|canary|probe|cycle|velocity
    change_id: str
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"seq": self.seq, "at": self.at, "kind": self.kind,
                "change_id": self.change_id,
                "detail": copy.deepcopy(self.detail)}


def propose_teaching_change(
        weaknesses: Mapping[str, float], *,
        heldout_delta: float,
        department: str = "anticipation") -> SelfProposedChange:
    """Turn measured weaknesses into a gate-ready self-proposal.

    Only mechanisms actually missed (weakness > 0) are patched --
    wave 36 measured that teaching everything destroys
    discrimination, so the patch is discriminative by
    construction, capped per mechanism, and carries its held-out
    evidence and invariant probes with it.
    """
    weak = {m: round(float(w), 4) for m, w in
            sorted((weaknesses or {}).items()) if float(w) > 0}
    patch = {f"prior_boost.{m}": min(0.12, round(0.04 + w, 4))
             for m, w in weak.items()}
    return SelfProposedChange(
        title="discriminative teaching for missed mechanisms",
        rationale=("curriculum eval split showed missed/buried "
                   "mechanisms: " + (", ".join(weak) or "none")),
        department=department,
        state_patch=patch,
        guards=("cross_tenant_leak", "discrimination_collapse"),
        surfaces=("anticipation",),
        tenants_affected=1,
        reversible=True,
        rollback_steps=("restore prior_boost.* to journalled "
                        "values",),
        evidence={"heldout_delta": float(heldout_delta)},
        invariants_touched=("foresight_discrimination",),
        invariant_probes={
            "foresight_discrimination":
                "held-out top10 recall does not fall after teach"})


class EvolutionLoop:
    """The wired loop: propose -> gate -> journal -> apply ->
    probe -> (rollback) -> measure velocity -> teach -> repeat."""

    name = "evolution_loop"

    def __init__(self, state: Optional[dict[str, Any]] = None, *,
                 engine: Optional[AnticipationEngine] = None,
                 velocity_reporter: Optional[Callable] = None,
                 clock: Callable[[], float] = time.time) -> None:
        self.state: dict[str, Any] = state if state is not None \
            else {}
        self.engine = engine or AnticipationEngine()
        # Port: tech_radar.velocity_from_ladder_entries (or any
        # callable entries->report).  Injected, never imported:
        # anticipation and tech_radar share a layer.
        self.velocity_reporter = velocity_reporter
        self.clock = clock
        self.journal: list[JournalEntry] = []
        self.foresight_samples: list[dict[str, Any]] = []
        self.weaknesses: dict[str, float] = {}
        self._applied: dict[str, dict[str, Any]] = {}
        self._seq = 0

    # -- journal -------------------------------------------------------
    def _log(self, kind: str, change_id: str,
             detail: Mapping[str, Any]) -> JournalEntry:
        self._seq += 1
        entry = JournalEntry(seq=self._seq, at=float(self.clock()),
                             kind=kind, change_id=change_id,
                             detail=dict(detail))
        self.journal.append(entry)
        return entry

    # -- gate before apply ----------------------------------------------
    def apply_change(
            self, change: SelfProposedChange, *,
            baseline_metrics: Optional[Mapping[str, float]] = None,
            candidate_metrics: Optional[Mapping[str, float]] = None,
            metric_tolerances: Optional[Mapping[str, float]] = None,
            lower_is_better: Sequence[str] = (),
            owner_override: bool = False,
            probes: Optional[Mapping[str, Callable[[], bool]]]
            = None,
            tenants: Sequence[str] = (),
            canary_health: Optional[Callable[[str, float], bool]]
            = None) -> dict[str, Any]:
        """The only door a self-proposed change may walk through.

        Journal-before-effect: the verdict and the exact prior
        values are journalled before the patch lands, so rollback
        is restoration, not reconstruction.  ``hold`` changes
        nothing.  A failing post-apply probe rolls back exactly.
        """
        verdict = evaluate_change(
            change, engine=self.engine, state=dict(self.state),
            baseline_metrics=baseline_metrics,
            candidate_metrics=candidate_metrics,
            metric_tolerances=metric_tolerances,
            lower_is_better=lower_is_better,
            owner_override=owner_override)
        self._log("verdict", change.change_id,
                  {"verdict": verdict.verdict,
                   "failures": [c.name for c in verdict.failures],
                   "title": change.title})
        if verdict.verdict == "hold":
            return {"ok": False, "applied": False,
                    "verdict": verdict.to_dict(),
                    "remediation": [c.remediation
                                    for c in verdict.failures
                                    if c.remediation],
                    "state_unchanged": True}
        prior = {k: copy.deepcopy(self.state[k])
                 if k in self.state else _ABSENT
                 for k in change.state_patch}
        self._log("apply", change.change_id,
                  {"patch_keys": sorted(change.state_patch),
                   "prior_journalled": True,
                   "verdict": verdict.verdict})
        # Canary staging over tenants when the gate staged it and
        # the caller named the tenant list; abort rolls back.
        stages = verdict.canary or [{"fraction": 1.0}]
        flipped: list[str] = []
        if tenants and len(stages) > 1:
            roster = list(tenants)
            for stage in stages:
                fraction = float(stage.get("fraction", 1.0))
                upto = max(1, round(len(roster) * fraction)) \
                    if fraction < 1.0 else len(roster)
                newly = [t for t in roster[:upto]
                         if t not in flipped]
                flipped.extend(newly)
                healthy = True
                if canary_health is not None:
                    healthy = all(canary_health(t, fraction)
                                  for t in newly)
                self._log("canary", change.change_id,
                          {"fraction": fraction,
                           "flipped": list(flipped),
                           "healthy": healthy})
                if not healthy:
                    self._restore(prior)
                    self._log("rollback", change.change_id,
                              {"reason": "canary_abort",
                               "fraction": fraction,
                               "tenants_rolled_back": flipped})
                    return {"ok": False, "applied": False,
                            "rolled_back": True,
                            "reason": "canary_abort",
                            "fraction": fraction,
                            "tenants_rolled_back": flipped,
                            "verdict": verdict.to_dict()}
        for key, value in change.state_patch.items():
            self.state[key] = copy.deepcopy(value)
        self._applied[change.change_id] = prior
        # Post-apply invariant probes: a probe that fails is a
        # rollback, not a note in a log nobody reads.
        probe_results: dict[str, bool] = {}
        for name, probe in (probes or {}).items():
            try:
                probe_results[name] = bool(probe())
            except Exception:  # a crashing probe is a failing one
                probe_results[name] = False
        if probe_results:
            self._log("probe", change.change_id,
                      {"results": probe_results})
        if probe_results and not all(probe_results.values()):
            self._restore(prior)
            self._applied.pop(change.change_id, None)
            self._log("rollback", change.change_id,
                      {"reason": "invariant_probe_failed",
                       "results": probe_results})
            return {"ok": False, "applied": False,
                    "rolled_back": True,
                    "reason": "invariant_probe_failed",
                    "probe_results": probe_results,
                    "verdict": verdict.to_dict()}
        return {"ok": True, "applied": True,
                "verdict": verdict.to_dict(),
                "canary_tenants": flipped,
                "probe_results": probe_results,
                "journal_seq": self._seq}

    def _restore(self, prior: Mapping[str, Any]) -> None:
        for key, value in prior.items():
            if value is _ABSENT:
                self.state.pop(key, None)
            else:
                self.state[key] = copy.deepcopy(value)

    def rollback_change(self, change_id: str) -> dict[str, Any]:
        """Undo an applied change from its journalled prior."""
        prior = self._applied.pop(change_id, None)
        if prior is None:
            return {"ok": False, "reason": "not_applied",
                    "change_id": change_id}
        self._restore(prior)
        self._log("rollback", change_id,
                  {"reason": "explicit_rollback"})
        return {"ok": True, "rolled_back": True,
                "change_id": change_id}

    # -- velocity feeding -------------------------------------------------
    def feed_velocity(self, ladder_entries: Sequence[Mapping],
                      *, foresight_by_at: Optional[Mapping]
                      = None, **kw: Any) -> dict[str, Any]:
        """Feed ladder entries + foresight into velocity; act on
        the verdict.  Without a bound reporter this refuses by
        name -- velocity is never faked locally."""
        if self.velocity_reporter is None:
            return {"ok": False, "reason": "velocity_unbound",
                    "detail": "bind tech_radar."
                              "velocity_from_ladder_entries via "
                              "bind_evolution_loop"}
        foresight = dict(foresight_by_at or {})
        for sample in self.foresight_samples:
            foresight.setdefault(sample["at"],
                                 sample["top10_recall"])
        report = self.velocity_reporter(
            list(ladder_entries), foresight_by_at=foresight, **kw)
        verdict = report.get("verdict", "")
        action = None
        if verdict in ("static_regression", "regressing",
                       "evolving_but_decaying",
                       "no_improvement_yet"):
            action = ("schedule_curriculum_cycle: velocity "
                      f"verdict {verdict} means standing still "
                      "is regressing")
        self._log("velocity", "",
                  {"verdict": verdict, "action": action,
                   "samples": report.get("samples")})
        return {"ok": True, "report": report, "action": action,
                "foresight_points": len(foresight)}

    # -- curriculum cycle + self-proposal --------------------------------
    def run_cycle(self, *, seed: int = 37, count: int = 108,
                  ladder_entries: Optional[Sequence[Mapping]]
                  = None,
                  apply_teaching: bool = False) -> dict[str, Any]:
        """One full turn: teach (weakness-targeted), record the
        foresight sample, propose the teaching change from the
        new weaknesses, and -- only if asked -- route it through
        the gate.  Velocity is re-fed when ladder entries ride
        along, closing the loop in one call."""
        cycle = curriculum_cycle(
            seed=seed, count=count,
            weaknesses=self.weaknesses or None)
        self.weaknesses = dict(cycle["next_weaknesses"])
        sample = {"at": float(self.clock()),
                  "top10_recall": cycle["after"]["top10_recall"],
                  "recall": cycle["after"]["recall"],
                  "seed": seed}
        self.foresight_samples.append(sample)
        proposal = propose_teaching_change(
            self.weaknesses,
            heldout_delta=cycle["top10_delta"])
        self._log("cycle", proposal.change_id,
                  {"seed": seed,
                   "top10_delta": cycle["top10_delta"],
                   "weak_mechanisms": sorted(
                       m for m, w in self.weaknesses.items()
                       if w > 0)})
        out: dict[str, Any] = {
            "ok": True, "cycle": cycle, "sample": sample,
            "proposal": proposal.to_dict(),
            "weaknesses": dict(self.weaknesses)}
        if apply_teaching and proposal.state_patch:
            out["teaching_apply"] = self.apply_change(proposal)
        elif apply_teaching:
            out["teaching_apply"] = {
                "ok": True, "applied": False,
                "reason": "no_weak_mechanisms: nothing to teach"}
        if ladder_entries is not None:
            out["velocity"] = self.feed_velocity(ladder_entries)
        return out

    # -- health ------------------------------------------------------------
    def health(self) -> dict[str, Any]:
        verdicts = [e.detail.get("verdict") for e in self.journal
                    if e.kind == "verdict"]
        return {"department": self.name, "ok": True,
                "journal_entries": len(self.journal),
                "applied_changes": sorted(self._applied),
                "gate_verdicts": verdicts,
                "rollbacks": sum(1 for e in self.journal
                                 if e.kind == "rollback"),
                "foresight_samples": len(self.foresight_samples),
                "weak_mechanisms": sorted(
                    m for m, w in self.weaknesses.items() if w > 0),
                "velocity_bound":
                    self.velocity_reporter is not None,
                "state_keys": sorted(self.state)}

    def status(self) -> dict[str, Any]:
        return self.health()

    def journal_dicts(self) -> list[dict[str, Any]]:
        return [e.to_dict() for e in self.journal]


class _Absent:
    """Sentinel: key did not exist before the patch."""

    def __repr__(self) -> str:  # pragma: no cover
        return "<absent>"


_ABSENT = _Absent()


def bind_evolution_loop(
        state: Optional[dict[str, Any]] = None, *,
        velocity_reporter: Optional[Callable] = None,
        engine: Optional[AnticipationEngine] = None,
        clock: Callable[[], float] = time.time) -> EvolutionLoop:
    """Integrator binding point.  Production passes
    ``tech_radar.velocity_from_ladder_entries`` as
    ``velocity_reporter`` and the live config/state mapping as
    ``state``; tests pass fakes.  The fingerprint names the
    binding so a health report can prove which loop is live."""
    loop = EvolutionLoop(state, engine=engine,
                         velocity_reporter=velocity_reporter,
                         clock=clock)
    loop.binding_fingerprint = hashlib.sha256(
        f"{velocity_reporter!r}|{sorted(loop.state)}"
        .encode()).hexdigest()[:16]
    return loop
