"""Deep foresight — Devon's pre-action rehearsal department (wave 55).

The base anticipation engine enumerates futures.  This layer makes the
rehearsal *operable* before Devon acts, and accountable after:

* **Unlikely-first pre-mortem** — the unlikely-but-severe tail and
  pairwise compositions are forced into the rehearsal even when their
  expected risk is small; averaging them away is how they bite.
* **Causal hypotheses with discriminating probes** — each top future
  becomes a falsifiable hypothesis (cause chain, predicted observables,
  a named falsifier, time-to-harm).  Probes are *executed* (injected
  legs), chosen by information value per second, and update the board
  in log-odds.  A probe that throws is data, not a crash, and loses
  reliability.  Effectful probes never run without explicit allowance.
* **Sibling hunt before the incident** — one seed (mechanism, surface,
  tenant, route) is generalised across every other surface / tenant /
  route and every mechanism sharing a broken invariant, so the class
  is hunted, not the instance Stephanie happened to report.
* **ETA with deadline risk** — learned duration quantiles per action,
  cold-start priors from traits, remaining-time and stall detection
  while work runs, and a miss-probability for any deadline.  Estimates
  calibrate themselves against actuals.
* **Improvised alternatives, verified before commitment** — fallback
  routes for a capability are dry-run verified *before* the primary
  path is attempted.  When the primary fails definitely, verified
  alternatives run in learned-reliability order.  When the outcome is
  *unknown* (ack lost), Devon reconciles before any alternative that
  could duplicate the visible effect — improvisation never spams.
* **Connected whole system** — a department/surface/dependency/tenant
  map propagates blast radius with decay and cycle safety, so a
  rehearsal names everything downstream, not just the action.
* **Learns from reality** — predictions are ledgered; outcomes score
  hits / misses / false alarms (Brier + calibration bins), feed priors
  back into the engine, retrain the ETA model, and demote probes and
  routes that misled.  Fixed-in-rehearsal is never claimed as proven:
  the ledger distinguishes predicted, prepared, and lived.

Nothing here cages Devon: ``hold`` is reserved for an unmitigated
catastrophic future with no verified alternative, and it names that
future.  Everything else proceeds with guards armed.  All legs
(probes, verify/execute callables, event sink, clock) are injected —
this module performs no I/O of its own and imports only its sibling
anticipation modules plus the standard library.
"""
from __future__ import annotations

import hashlib
import math
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence

from .engine import AnticipationEngine, PreMortem
from .scenarios import MECHANISMS, Scenario
from .world import ActionSpec

__all__ = [
    "AlternativePlanner", "ArmedProbe", "BlastRadius", "CausalHypothesis",
    "DeepForesight", "DeepRehearsal", "DefiniteFailure", "EtaEstimate",
    "EtaModel", "ExecutionReport", "HypothesisBoard", "IncidentSeed",
    "LearningReport", "PreparedAlternative", "ProbeOutcome", "ProbeReport",
    "ProbeRun", "RehearsalLedger", "RouteLeg", "SiblingCandidate",
    "SystemMap", "UnknownOutcome", "sibling_hunt",
]

_MECH = {m.name: m for m in MECHANISMS}


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def _logit(p: float) -> float:
    p = _clamp(p, 1e-6, 1 - 1e-6)
    return math.log(p / (1 - p))


# ---------------------------------------------------------------------------
# Causal hypotheses + discriminating probes
# ---------------------------------------------------------------------------

@dataclass
class ProbeOutcome:
    """What a probe leg observed. ``supports`` is -1..1: positive
    evidence for the hypothesis, negative against, 0 inconclusive."""
    supports: float
    observed: str = ""
    latency_s: float = 0.0

    def __post_init__(self) -> None:
        self.supports = _clamp(float(self.supports), -1.0, 1.0)


@dataclass
class ArmedProbe:
    """A detection check prepared before acting. ``leg`` is the injected
    callable returning ProbeOutcome | bool | dict; ``safety`` is
    ``read_only`` | ``reversible`` | ``effectful``."""
    name: str
    mechanism: str
    description: str
    leg: Callable[[], Any] | None = None
    safety: str = "read_only"
    cost_s: float = 0.1
    discrimination: float = 0.8      # how sharply it separates truth
    expected_if_true: str = ""
    falsifier: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "mechanism": self.mechanism,
                "description": self.description, "safety": self.safety,
                "cost_s": self.cost_s, "armed": self.leg is not None,
                "expected_if_true": self.expected_if_true,
                "falsifier": self.falsifier}


@dataclass
class CausalHypothesis:
    """One falsifiable causal story about how the action goes wrong."""
    mechanism: str
    story: str
    chain: tuple[str, ...]           # cause -> ... -> visible harm
    prior: float
    breaks: tuple[str, ...] = ()
    observables: tuple[str, ...] = ()
    falsifier: str = ""
    time_to_harm_s: float = 60.0     # rehearsed window before harm lands
    impact: float = 0.5
    _log_odds: float = field(init=False, repr=False)
    evidence: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.prior = _clamp(self.prior, 0.001, 0.999)
        self._log_odds = _logit(self.prior)

    @property
    def posterior(self) -> float:
        return _sigmoid(self._log_odds)

    @property
    def risk(self) -> float:
        return self.posterior * self.impact

    def update(self, outcome: ProbeOutcome, *, probe: str,
               discrimination: float = 0.8,
               reliability: float = 1.0) -> float:
        """Log-odds update scaled by how discriminating and how
        historically reliable the probe is. Inconclusive moves nothing."""
        delta = outcome.supports * 2.2 * _clamp(discrimination, 0, 1) \
            * _clamp(reliability, 0, 1)
        self._log_odds += delta
        self.evidence.append({"probe": probe, "supports": outcome.supports,
                              "observed": outcome.observed,
                              "delta": round(delta, 4),
                              "posterior": round(self.posterior, 4)})
        return self.posterior

    def to_dict(self) -> dict[str, Any]:
        return {"mechanism": self.mechanism, "story": self.story,
                "chain": list(self.chain), "prior": round(self.prior, 4),
                "posterior": round(self.posterior, 4),
                "impact": self.impact, "risk": round(self.risk, 4),
                "breaks": list(self.breaks),
                "observables": list(self.observables),
                "falsifier": self.falsifier,
                "time_to_harm_s": self.time_to_harm_s,
                "evidence": list(self.evidence)}


@dataclass
class ProbeRun:
    probe: str
    mechanism: str
    status: str          # ran | skipped_effectful | skipped_no_leg | failed
    supports: float = 0.0
    observed: str = ""
    posterior_after: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"probe": self.probe, "mechanism": self.mechanism,
                "status": self.status, "supports": self.supports,
                "observed": self.observed,
                "posterior_after": self.posterior_after}


@dataclass
class ProbeReport:
    runs: list[ProbeRun]
    spent_s: float
    leading: str | None
    settled: bool        # a hypothesis crossed the confidence bar

    def to_dict(self) -> dict[str, Any]:
        return {"runs": [r.to_dict() for r in self.runs],
                "spent_s": round(self.spent_s, 4),
                "leading": self.leading, "settled": self.settled}


class HypothesisBoard:
    """Ranked hypotheses + value-of-information probe execution."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self.hypotheses: dict[str, CausalHypothesis] = {}
        self.probes: list[ArmedProbe] = []
        self.probe_reliability: dict[str, float] = {}

    def add(self, hyp: CausalHypothesis,
            probes: Iterable[ArmedProbe] = ()) -> CausalHypothesis:
        cur = self.hypotheses.get(hyp.mechanism)
        if cur is None or hyp.risk > cur.risk:
            self.hypotheses[hyp.mechanism] = hyp
            cur = hyp
        for p in probes:
            if all(p.name != q.name for q in self.probes):
                self.probes.append(p)
        return cur

    def ranked(self) -> list[CausalHypothesis]:
        return sorted(self.hypotheses.values(), key=lambda h: -h.risk)

    def _value(self, probe: ArmedProbe) -> float:
        hyp = self.hypotheses.get(probe.mechanism)
        if hyp is None:
            return 0.0
        p = hyp.posterior
        uncertainty = 4.0 * p * (1.0 - p)          # peaks at p=0.5
        rel = self.probe_reliability.get(probe.name, 0.85)
        return (uncertainty * probe.discrimination * rel
                * (0.3 + hyp.impact)) / max(probe.cost_s, 0.01)

    @staticmethod
    def _coerce(raw: Any) -> ProbeOutcome:
        if isinstance(raw, ProbeOutcome):
            return raw
        if isinstance(raw, bool):
            return ProbeOutcome(1.0 if raw else -1.0, observed=str(raw))
        if isinstance(raw, Mapping):
            return ProbeOutcome(float(raw.get("supports", 0.0)),
                                str(raw.get("observed", "")),
                                float(raw.get("latency_s", 0.0)))
        if isinstance(raw, (int, float)):
            return ProbeOutcome(float(raw))
        return ProbeOutcome(0.0, observed=f"unreadable probe result {raw!r}")

    def run_probes(self, *, budget_s: float = 5.0,
                   allow_effectful: bool = False,
                   confidence: float = 0.92) -> ProbeReport:
        """Execute armed probes best-value-first within ``budget_s`` of
        declared probe cost. Stops early once a hypothesis settles.
        Probe legs that raise are recorded and demoted, never fatal."""
        runs: list[ProbeRun] = []
        spent = 0.0
        pending = sorted(self.probes, key=lambda p: -self._value(p))
        for probe in pending:
            hyp = self.hypotheses.get(probe.mechanism)
            if hyp is not None and hyp.posterior >= confidence:
                break
            if probe.leg is None:
                runs.append(ProbeRun(probe.name, probe.mechanism,
                                     "skipped_no_leg"))
                continue
            if probe.safety == "effectful" and not allow_effectful:
                runs.append(ProbeRun(probe.name, probe.mechanism,
                                     "skipped_effectful"))
                continue
            if spent + probe.cost_s > budget_s and runs:
                break
            spent += probe.cost_s
            t0 = self._clock()
            try:
                outcome = self._coerce(probe.leg())
            except Exception as exc:  # probe failure is itself evidence
                rel = self.probe_reliability.get(probe.name, 0.85)
                self.probe_reliability[probe.name] = max(0.1, rel * 0.6)
                runs.append(ProbeRun(
                    probe.name, probe.mechanism, "failed",
                    observed=f"{type(exc).__name__}: {exc}"))
                continue
            if not outcome.latency_s:
                outcome.latency_s = max(0.0, self._clock() - t0)
            rel = self.probe_reliability.get(probe.name, 0.85)
            post = hyp.update(outcome, probe=probe.name,
                              discrimination=probe.discrimination,
                              reliability=rel) if hyp else None
            runs.append(ProbeRun(probe.name, probe.mechanism, "ran",
                                 outcome.supports, outcome.observed, post))
        ranked = self.ranked()
        leading = ranked[0].mechanism if ranked else None
        settled = bool(ranked and ranked[0].posterior >= confidence)
        return ProbeReport(runs, spent, leading, settled)

    def learn_probe_outcome(self, probe: str, *, was_right: bool) -> float:
        rel = self.probe_reliability.get(probe, 0.85)
        rel = _clamp(rel + (0.08 if was_right else -0.18), 0.1, 0.99)
        self.probe_reliability[probe] = rel
        return rel


# ---------------------------------------------------------------------------
# ETA model
# ---------------------------------------------------------------------------

@dataclass
class EtaEstimate:
    key: str
    p50_s: float
    p90_s: float
    samples: int
    confidence: float            # 0..1, grows with lived samples
    basis: str                   # learned | cold_prior | blended
    deadline_s: float | None = None
    deadline_miss_prob: float | None = None
    remaining_p50_s: float | None = None
    stalled: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "p50_s": round(self.p50_s, 3),
                "p90_s": round(self.p90_s, 3), "samples": self.samples,
                "confidence": round(self.confidence, 3),
                "basis": self.basis, "deadline_s": self.deadline_s,
                "deadline_miss_prob": (None if self.deadline_miss_prob
                                       is None else
                                       round(self.deadline_miss_prob, 4)),
                "remaining_p50_s": (None if self.remaining_p50_s is None
                                    else round(self.remaining_p50_s, 3)),
                "stalled": self.stalled}

    def summary(self) -> str:
        txt = (f"ETA ~{self.p50_s:.0f}s typical, {self.p90_s:.0f}s "
               f"p90 ({self.basis}, n={self.samples})")
        if self.deadline_miss_prob is not None:
            txt += f"; deadline miss risk {self.deadline_miss_prob:.0%}"
        if self.stalled:
            txt += "; STALLED past p90 with no progress"
        return txt


_TRAIT_MULT = {"fan_out": 2.5, "multi_surface": 2.0, "external": 1.8,
               "long_running": 6.0, "deploy": 8.0, "repeated": 1.5,
               "multi_tenant": 1.6, "stateful": 1.3}


class EtaModel:
    """Learned duration quantiles with cold-start trait priors,
    deadline-miss probability, stall detection, self-calibration."""

    def __init__(self) -> None:
        self._samples: dict[str, list[float]] = {}
        self._calibration: dict[str, float] = {}   # actual/predicted EMA
        self._lock = threading.RLock()

    def observe(self, key: str, duration_s: float, *,
                predicted_p50_s: float | None = None) -> None:
        if duration_s <= 0:
            return
        with self._lock:
            s = self._samples.setdefault(key, [])
            s.append(float(duration_s))
            del s[:-200]                            # bounded memory
            if predicted_p50_s and predicted_p50_s > 0:
                ratio = _clamp(duration_s / predicted_p50_s, 0.2, 5.0)
                cur = self._calibration.get(key, 1.0)
                self._calibration[key] = cur + 0.25 * (ratio - cur)

    @staticmethod
    def _quantile(sorted_vals: Sequence[float], q: float) -> float:
        if not sorted_vals:
            return 0.0
        pos = q * (len(sorted_vals) - 1)
        lo, hi = int(math.floor(pos)), int(math.ceil(pos))
        if lo == hi:
            return sorted_vals[lo]
        return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) \
            * (pos - lo)

    def estimate(self, key: str, *, traits: Iterable[str] = (),
                 deadline_s: float | None = None,
                 elapsed_s: float = 0.0,
                 progress: float | None = None) -> EtaEstimate:
        with self._lock:
            samples = sorted(self._samples.get(key, []))
            calib = self._calibration.get(key, 1.0)
        cold = 2.0
        for t in traits:
            cold *= _TRAIT_MULT.get(t, 1.0)
        n = len(samples)
        if n >= 8:
            p50 = self._quantile(samples, 0.5)
            p90 = self._quantile(samples, 0.9)
            basis, confidence = "learned", _clamp(0.55 + n / 100, 0, 0.95)
        elif n:
            w = n / 8.0
            p50 = w * self._quantile(samples, 0.5) + (1 - w) * cold
            p90 = w * self._quantile(samples, 0.9) + (1 - w) * cold * 3
            basis, confidence = "blended", 0.25 + 0.4 * w
        else:
            p50, p90, basis, confidence = cold, cold * 3, "cold_prior", 0.2
        p50 *= calib
        p90 = max(p90 * calib, p50 * 1.2)
        miss = None
        if deadline_s is not None and deadline_s > 0:
            # Lognormal fit through p50/p90.
            sigma = max(0.15, math.log(p90 / p50) / 1.2816)
            z = (math.log(deadline_s) - math.log(p50)) / sigma
            miss = _clamp(0.5 * math.erfc(z / math.sqrt(2)), 0.0, 1.0)
        remaining = None
        stalled = False
        if elapsed_s > 0:
            if progress is not None and 0 < progress < 1:
                remaining = max(0.0, elapsed_s / progress - elapsed_s)
            else:
                remaining = max(0.0, p50 - elapsed_s)
            stalled = elapsed_s > p90 and (progress is None
                                           or progress < 0.95)
        return EtaEstimate(key, p50, p90, n, confidence, basis,
                           deadline_s, miss, remaining, stalled)

    def export_state(self) -> dict[str, Any]:
        with self._lock:
            return {"samples": {k: list(v)
                                for k, v in self._samples.items()},
                    "calibration": dict(self._calibration)}

    def import_state(self, state: Mapping[str, Any]) -> None:
        with self._lock:
            for k, v in (state.get("samples") or {}).items():
                self._samples[str(k)] = [float(x) for x in v][-200:]
            for k, v in (state.get("calibration") or {}).items():
                self._calibration[str(k)] = float(v)


# ---------------------------------------------------------------------------
# Sibling hunt
# ---------------------------------------------------------------------------

@dataclass
class IncidentSeed:
    mechanism: str
    surface: str = ""
    tenant: str = ""
    route: str = ""
    detail: str = ""


@dataclass
class SiblingCandidate:
    mechanism: str
    surface: str
    tenant: str
    route: str
    axis: str                # surface | tenant | route | mechanism | timing
    why: str
    score: float
    check: str               # how to verify this sibling is clean/bitten
    checked: bool = False
    context: str = ""        # timing/state variant, when axis == timing

    @property
    def signature(self) -> str:
        raw = "|".join([self.mechanism, self.surface, self.tenant,
                        self.route, self.context])
        return hashlib.sha256(raw.encode()).hexdigest()[:12]

    def to_dict(self) -> dict[str, Any]:
        return {"mechanism": self.mechanism, "surface": self.surface,
                "tenant": self.tenant, "route": self.route,
                "axis": self.axis, "why": self.why,
                "score": round(self.score, 4), "check": self.check,
                "checked": self.checked, "context": self.context,
                "signature": self.signature}


def sibling_hunt(seed: IncidentSeed, *,
                 surfaces: Iterable[str] = (),
                 tenants: Iterable[str] = (),
                 routes: Iterable[str] = (),
                 checked_signatures: Iterable[str] = (),
                 priors: Mapping[str, float] | None = None,
                 limit: int = 40) -> list[SiblingCandidate]:
    """Generalise one seed across the whole system before it bites
    elsewhere: other surfaces, other tenants (strangers first — Devon
    is public-first), other routes, and every mechanism that breaks a
    shared invariant. The seed itself is excluded; already-checked
    siblings are demoted, never silently dropped."""
    priors = priors or {}
    checked = set(checked_signatures)
    mech = _MECH.get(seed.mechanism)
    breaks = set(mech.breaks) if mech else set()
    base_probe = mech.probe if mech else "reconcile intent vs receipts"
    out: dict[str, SiblingCandidate] = {}

    def add(c: SiblingCandidate) -> None:
        if not c.context and (c.mechanism, c.surface, c.tenant,
                              c.route) == (seed.mechanism, seed.surface,
                                           seed.tenant, seed.route):
            return
        c.checked = c.signature in checked
        if c.checked:
            c.score *= 0.25
        cur = out.get(c.signature)
        if cur is None or c.score > cur.score:
            out[c.signature] = c

    for s in surfaces:
        if s != seed.surface:
            add(SiblingCandidate(
                seed.mechanism, s, seed.tenant, seed.route, "surface",
                f"same mechanism, sibling surface {s!r} — surface "
                "parity is a gate, a fix on one surface proves nothing "
                "about the other", 0.9, base_probe))
    for t in tenants:
        if t != seed.tenant:
            stranger = t in ("stranger", "new_tenant", "unknown")
            add(SiblingCandidate(
                seed.mechanism, seed.surface, t, seed.route, "tenant",
                "public-first: a tenant Devon has never met hits the "
                "path the owner never exercises" if stranger else
                f"same mechanism under tenant {t!r}; tenant-scoped "
                "state may diverge", 0.95 if stranger else 0.8,
                base_probe + "; assert tenant isolation canary"))
    for r in routes:
        if r != seed.route:
            add(SiblingCandidate(
                seed.mechanism, seed.surface, seed.tenant, r, "route",
                f"alternate route {r!r} reaches the same effect by a "
                "different path with different failure modes", 0.85,
                base_probe))
    for other in MECHANISMS:
        if other.name == seed.mechanism:
            continue
        shared = breaks & set(other.breaks)
        if shared:
            add(SiblingCandidate(
                other.name, seed.surface, seed.tenant, seed.route,
                "mechanism",
                f"shares broken invariant(s) {sorted(shared)} with "
                f"{seed.mechanism}: {other.story}",
                0.55 + 0.1 * len(shared)
                + priors.get(other.name, 0.0),
                other.probe))
    # Timing/state siblings of the seed mechanism itself.
    for label, why in (("fresh_install", "first run / empty state"),
                       ("during_restart", "restart replay window"),
                       ("under_burst", "burst load changes ordering"),
                       ("half_migrated", "half-applied deploy state")):
        add(SiblingCandidate(
            seed.mechanism, seed.surface, seed.tenant,
            seed.route, "timing",
            f"same mechanism at {label}: {why}", 0.6, base_probe,
            context=label))
    ranked = sorted(out.values(), key=lambda c: -c.score)
    return ranked[:limit]


# ---------------------------------------------------------------------------
# Improvised alternatives — verified before commitment
# ---------------------------------------------------------------------------

class DefiniteFailure(Exception):
    """The primary path failed and definitely produced no effect."""


class UnknownOutcome(Exception):
    """The primary path may have produced its effect (ack lost, timeout
    after send). Blind retry risks a duplicate visible effect."""


@dataclass
class RouteLeg:
    """One way to achieve a capability. ``verify`` is a dry-run leg
    (no visible effect); ``execute`` performs it. ``duplicates_effect``
    marks routes whose execution would repeat a user-visible effect."""
    name: str
    capability: str
    execute: Callable[[], Any] | None = None
    verify: Callable[[], Any] | None = None
    cost: float = 1.0
    risk: float = 0.2
    duplicates_effect: bool = True
    successes: int = 0
    failures: int = 0
    verified: bool | None = None
    verify_detail: str = ""

    @property
    def reliability(self) -> float:
        # Laplace-smoothed lived reliability; untested is 0.5, not 1.
        return (self.successes + 1) / (self.successes + self.failures + 2)

    def score(self) -> float:
        verified_bonus = 0.35 if self.verified else 0.0
        return (self.reliability + verified_bonus
                - 0.1 * self.cost - 0.3 * self.risk)

    def run_verify(self) -> bool:
        if self.verify is None:
            self.verified = None
            self.verify_detail = "no verify leg; unverifiable in advance"
            return False
        try:
            ok = self.verify()
            self.verified = bool(ok) if not isinstance(ok, Mapping) \
                else bool(ok.get("ok", False))
            self.verify_detail = str(ok)[:200]
        except Exception as exc:
            self.verified = False
            self.verify_detail = f"{type(exc).__name__}: {exc}"
        return bool(self.verified)

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "capability": self.capability,
                "cost": self.cost, "risk": self.risk,
                "duplicates_effect": self.duplicates_effect,
                "reliability": round(self.reliability, 4),
                "verified": self.verified,
                "verify_detail": self.verify_detail,
                "successes": self.successes, "failures": self.failures}


PreparedAlternative = RouteLeg


@dataclass
class ExecutionReport:
    capability: str
    status: str     # primary | alternative | reconciled | needs_reconciliation | exhausted
    route_used: str | None
    result: Any = None
    attempts: list[dict[str, Any]] = field(default_factory=list)
    improvised: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"capability": self.capability, "status": self.status,
                "route_used": self.route_used,
                "result": repr(self.result)[:200],
                "attempts": list(self.attempts),
                "improvised": self.improvised}


class AlternativePlanner:
    """Registry of routes per capability; prepares (verifies) fallbacks
    before action and improvises through them when reality diverges."""

    def __init__(self) -> None:
        self._routes: dict[str, list[RouteLeg]] = {}
        self._lock = threading.RLock()

    def register(self, leg: RouteLeg) -> RouteLeg:
        with self._lock:
            legs = self._routes.setdefault(leg.capability, [])
            legs[:] = [l for l in legs if l.name != leg.name] + [leg]
        return leg

    def routes(self, capability: str) -> list[RouteLeg]:
        with self._lock:
            return sorted(self._routes.get(capability, []),
                          key=lambda l: -l.score())

    def prepare(self, capability: str) -> list[RouteLeg]:
        """Verify every fallback *now*, while nothing is on fire.
        Returns routes ranked verified-first by learned score."""
        legs = self.routes(capability)
        for leg in legs:
            leg.run_verify()
        return sorted(legs, key=lambda l: (l.verified is not True,
                                           -l.score()))

    def execute(self, capability: str,
                primary: Callable[[], Any], *,
                primary_name: str = "primary",
                reconcile: Callable[[], Any] | None = None,
                ) -> ExecutionReport:
        """Run primary; improvise on failure.

        DefiniteFailure (or any ordinary exception from a leg the
        caller knows is effect-free on failure — pass DefiniteFailure
        to say so; unknown exceptions are treated as unknown outcome)
        routes to verified alternatives. UnknownOutcome reconciles
        first: effect present -> done, no duplicate; effect absent ->
        alternatives; inconclusive -> only non-duplicating
        alternatives may run, else ``needs_reconciliation`` is
        reported honestly instead of spamming the user."""
        attempts: list[dict[str, Any]] = []
        try:
            result = primary()
            attempts.append({"route": primary_name, "outcome": "success"})
            return ExecutionReport(capability, "primary", primary_name,
                                   result, attempts)
        except DefiniteFailure as exc:
            attempts.append({"route": primary_name,
                             "outcome": "definite_failure",
                             "detail": str(exc)})
        except UnknownOutcome as exc:
            attempts.append({"route": primary_name,
                             "outcome": "unknown", "detail": str(exc)})
            verdict = self._reconcile(reconcile, attempts)
            if verdict == "effect_present":
                return ExecutionReport(capability, "reconciled",
                                       primary_name, None, attempts,
                                       improvised=True)
            if verdict == "inconclusive":
                safe = [l for l in self.prepare(capability)
                        if not l.duplicates_effect and l.verified]
                if not safe:
                    return ExecutionReport(
                        capability, "needs_reconciliation", None, None,
                        attempts, improvised=True)
                return self._try_legs(capability, safe, attempts)
        except Exception as exc:
            # Unclassified failure: assume the effect may have happened.
            attempts.append({"route": primary_name, "outcome": "unknown",
                             "detail": f"{type(exc).__name__}: {exc}"})
            verdict = self._reconcile(reconcile, attempts)
            if verdict == "effect_present":
                return ExecutionReport(capability, "reconciled",
                                       primary_name, None, attempts,
                                       improvised=True)
            if verdict == "inconclusive":
                safe = [l for l in self.prepare(capability)
                        if not l.duplicates_effect and l.verified]
                if not safe:
                    return ExecutionReport(
                        capability, "needs_reconciliation", None, None,
                        attempts, improvised=True)
                return self._try_legs(capability, safe, attempts)
        legs = [l for l in self.prepare(capability) if l.verified]
        if not legs:
            attempts.append({"route": None,
                             "outcome": "no_verified_alternative"})
            return ExecutionReport(capability, "exhausted", None, None,
                                   attempts, improvised=True)
        return self._try_legs(capability, legs, attempts)

    @staticmethod
    def _reconcile(reconcile, attempts) -> str:
        if reconcile is None:
            attempts.append({"route": "reconcile",
                             "outcome": "inconclusive",
                             "detail": "no reconcile leg supplied"})
            return "inconclusive"
        try:
            raw = reconcile()
        except Exception as exc:
            attempts.append({"route": "reconcile",
                             "outcome": "inconclusive",
                             "detail": f"{type(exc).__name__}: {exc}"})
            return "inconclusive"
        if isinstance(raw, Mapping):
            present = raw.get("effect_present")
        elif isinstance(raw, bool):
            present = raw
        else:
            present = None
        verdict = ("effect_present" if present is True else
                   "effect_absent" if present is False else "inconclusive")
        attempts.append({"route": "reconcile", "outcome": verdict})
        return verdict

    def _try_legs(self, capability, legs, attempts) -> ExecutionReport:
        for leg in legs:
            if leg.execute is None:
                attempts.append({"route": leg.name,
                                 "outcome": "no_execute_leg"})
                continue
            try:
                result = leg.execute()
            except Exception as exc:
                leg.failures += 1
                attempts.append({"route": leg.name, "outcome": "failed",
                                 "detail": f"{type(exc).__name__}: {exc}"})
                continue
            leg.successes += 1
            attempts.append({"route": leg.name, "outcome": "success"})
            return ExecutionReport(capability, "alternative", leg.name,
                                   result, attempts, improvised=True)
        return ExecutionReport(capability, "exhausted", None, None,
                               attempts, improvised=True)

    def export_state(self) -> dict[str, Any]:
        with self._lock:
            return {cap: [{"name": l.name, "successes": l.successes,
                           "failures": l.failures} for l in legs]
                    for cap, legs in self._routes.items()}

    def import_state(self, state: Mapping[str, Any]) -> None:
        with self._lock:
            for cap, rows in (state or {}).items():
                by_name = {l.name: l for l in self._routes.get(cap, [])}
                for row in rows or []:
                    leg = by_name.get(row.get("name"))
                    if leg:
                        leg.successes = int(row.get("successes", 0))
                        leg.failures = int(row.get("failures", 0))


# ---------------------------------------------------------------------------
# Connected whole-system map
# ---------------------------------------------------------------------------

@dataclass
class BlastRadius:
    starts: tuple[str, ...]
    affected: list[dict[str, Any]]     # node, kind, strength, path
    invariants_at_risk: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {"starts": list(self.starts), "affected": self.affected,
                "invariants_at_risk": self.invariants_at_risk}


class SystemMap:
    """Departments, surfaces, dependencies, tenants as one graph.
    Edges point from a node to what its failure can hurt."""

    def __init__(self) -> None:
        self.kinds: dict[str, str] = {}
        self.invariants: dict[str, tuple[str, ...]] = {}
        self.edges: dict[str, list[tuple[str, float]]] = {}

    def add_node(self, name: str, kind: str = "thing",
                 invariants: Iterable[str] = ()) -> str:
        self.kinds[name] = kind
        if invariants:
            self.invariants[name] = tuple(invariants)
        self.edges.setdefault(name, [])
        return name

    def link(self, src: str, dst: str, strength: float = 0.7, *,
             src_kind: str = "thing", dst_kind: str = "thing") -> None:
        if src not in self.kinds:
            self.add_node(src, src_kind)
        if dst not in self.kinds:
            self.add_node(dst, dst_kind)
        self.edges[src] = [(d, s) for d, s in self.edges[src]
                           if d != dst] + [(dst, _clamp(strength, 0, 1))]

    def blast_radius(self, starts: Iterable[str], *,
                     depth: int = 4,
                     min_strength: float = 0.05) -> BlastRadius:
        starts = tuple(starts)
        best: dict[str, tuple[float, list[str]]] = {
            s: (1.0, [s]) for s in starts}
        frontier = dict(best)
        for _ in range(depth):
            nxt: dict[str, tuple[float, list[str]]] = {}
            for node, (strength, path) in frontier.items():
                for dst, w in self.edges.get(node, []):
                    if dst in path:            # cycle-safe
                        continue
                    s2 = strength * w
                    if s2 < min_strength:
                        continue
                    if dst not in nxt or s2 > nxt[dst][0]:
                        nxt[dst] = (s2, path + [dst])
            for node, val in nxt.items():
                if node not in best or val[0] > best[node][0]:
                    best[node] = val
            frontier = nxt
            if not frontier:
                break
        affected = [{"node": n, "kind": self.kinds.get(n, "thing"),
                     "strength": round(s, 4), "path": p}
                    for n, (s, p) in sorted(best.items(),
                                            key=lambda kv: -kv[1][0])
                    if n not in starts]
        inv = sorted({i for n in best
                      for i in self.invariants.get(n, ())})
        return BlastRadius(starts, affected, inv)

    @classmethod
    def from_action(cls, action: ActionSpec) -> "SystemMap":
        m = cls()
        root = m.add_node("action", "action")
        for s in action.surfaces:
            m.link(root, f"surface:{s}", 0.9, dst_kind="surface")
        for t in action.tenants:
            m.link(root, f"tenant:{t}", 0.9, dst_kind="tenant")
        for d in action.dependencies:
            m.link(f"dependency:{d}", root, 0.8, src_kind="dependency")
            m.link(root, f"dependency:{d}", 0.4, dst_kind="dependency")
        return m


# ---------------------------------------------------------------------------
# Prediction ledger — learns from lived reality
# ---------------------------------------------------------------------------

@dataclass
class LearningReport:
    session_id: str
    hits: list[str]
    misses: list[str]            # happened, not predicted loudly
    false_alarms: list[str]      # predicted loudly, did not happen
    brier: float
    prior_boosts: dict[str, float]

    def to_dict(self) -> dict[str, Any]:
        return {"session_id": self.session_id, "hits": self.hits,
                "misses": self.misses, "false_alarms": self.false_alarms,
                "brier": round(self.brier, 4),
                "prior_boosts": self.prior_boosts}


class RehearsalLedger:
    """Predictions vs outcomes: Brier score, calibration bins, and the
    honest distinction between rehearsed, prepared, and lived."""

    def __init__(self) -> None:
        self._open: dict[str, dict[str, Any]] = {}
        self._closed: list[dict[str, Any]] = []
        self._lock = threading.RLock()

    def record_prediction(self, session_id: str,
                          predicted: Mapping[str, float], *,
                          eta_p50_s: float | None = None,
                          action: str = "") -> None:
        with self._lock:
            self._open[session_id] = {
                "predicted": {k: _clamp(float(v), 0, 1)
                              for k, v in predicted.items()},
                "eta_p50_s": eta_p50_s, "action": action}

    def record_outcome(self, session_id: str,
                       actual_mechanisms: Iterable[str]) -> LearningReport:
        actual = set(actual_mechanisms)
        with self._lock:
            entry = self._open.pop(session_id, {"predicted": {}})
            predicted: dict[str, float] = entry.get("predicted", {})
            universe = set(predicted) | actual
            hits, misses, false_alarms, boosts = [], [], [], {}
            sq = 0.0
            for mech in sorted(universe):
                p = predicted.get(mech, 0.02)
                happened = mech in actual
                sq += (p - (1.0 if happened else 0.0)) ** 2
                if happened and p >= 0.15:
                    hits.append(mech)
                    boosts[mech] = 0.06
                elif happened:
                    misses.append(mech)
                    boosts[mech] = 0.18      # missed futures teach hardest
                elif p >= 0.5:
                    false_alarms.append(mech)
            brier = sq / len(universe) if universe else 0.0
            self._closed.append({
                "session_id": session_id, "predicted": predicted,
                "actual": sorted(actual), "brier": brier,
                "eta_p50_s": entry.get("eta_p50_s")})
            del self._closed[:-500]
            return LearningReport(session_id, hits, misses,
                                  false_alarms, brier, boosts)

    def calibration(self) -> dict[str, Any]:
        """Predicted-probability bins vs lived frequency."""
        bins: dict[str, list[int]] = {}
        with self._lock:
            closed = list(self._closed)
        for entry in closed:
            actual = set(entry["actual"])
            for mech, p in entry["predicted"].items():
                label = f"{int(p * 5) / 5:.1f}-{int(p * 5) / 5 + 0.2:.1f}"
                b = bins.setdefault(label, [0, 0])
                b[0] += 1
                b[1] += 1 if mech in actual else 0
        return {"sessions_closed": len(closed),
                "mean_brier": (round(sum(e["brier"] for e in closed)
                                     / len(closed), 4) if closed else None),
                "bins": {k: {"predicted": v[0], "happened": v[1],
                             "frequency": round(v[1] / v[0], 3)}
                         for k, v in sorted(bins.items())}}

    def export_state(self) -> dict[str, Any]:
        with self._lock:
            return {"open": self._open, "closed": self._closed}

    def import_state(self, state: Mapping[str, Any]) -> None:
        with self._lock:
            self._open = dict(state.get("open") or {})
            self._closed = list(state.get("closed") or [])[-500:]


# ---------------------------------------------------------------------------
# Deep rehearsal facade
# ---------------------------------------------------------------------------

_TIME_TO_HARM = {"during_restart": 5.0, "under_burst": 10.0,
                 "at_expiry_boundary": 30.0, "during_deploy": 120.0,
                 "clock_skewed": 300.0, "long_delayed": 3600.0}


@dataclass
class DeepRehearsal:
    session_id: str
    base: PreMortem
    unlikely_forced: list[Scenario]
    board: HypothesisBoard
    siblings: list[SiblingCandidate]
    eta: EtaEstimate
    alternatives: list[RouteLeg]
    blast: BlastRadius
    verdict: str
    verdict_reason: str
    checklist: list[str]

    @property
    def armed_probes(self) -> list[ArmedProbe]:
        return list(self.board.probes)

    def to_dict(self) -> dict[str, Any]:
        return {"session_id": self.session_id,
                "verdict": self.verdict,
                "verdict_reason": self.verdict_reason,
                "base": self.base.to_dict(),
                "unlikely_forced": [s.to_dict()
                                    for s in self.unlikely_forced],
                "hypotheses": [h.to_dict() for h in self.board.ranked()],
                "siblings": [s.to_dict() for s in self.siblings],
                "eta": self.eta.to_dict(),
                "alternatives": [a.to_dict() for a in self.alternatives],
                "blast_radius": self.blast.to_dict(),
                "checklist": list(self.checklist)}

    def summary(self) -> str:
        lines = [f"deep rehearsal: {self.base.action.description}",
                 f"verdict: {self.verdict} — {self.verdict_reason}",
                 self.eta.summary(),
                 f"unlikely tail forced in: "
                 f"{len(self.unlikely_forced)} scenario(s); "
                 f"siblings to hunt: {len(self.siblings)}; "
                 f"verified alternatives: "
                 f"{sum(1 for a in self.alternatives if a.verified)}"
                 f"/{len(self.alternatives)}"]
        lines += [f"  [ ] {c}" for c in self.checklist[:8]]
        return "\n".join(lines)


class DeepForesight:
    """Standalone deep-rehearsal department; composes the base engine,
    ETA model, alternative planner, system map and ledger, and emits
    events to an injected sink (a failing sink is recorded, never
    fatal — foresight must not become the outage)."""

    name = "deep_foresight"

    def __init__(self, engine: AnticipationEngine | None = None, *,
                 eta: EtaModel | None = None,
                 planner: AlternativePlanner | None = None,
                 system_map: SystemMap | None = None,
                 sink: Callable[[dict[str, Any]], Any] | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self.engine = engine or AnticipationEngine()
        self.eta_model = eta or EtaModel()
        self.planner = planner or AlternativePlanner()
        self.system_map = system_map
        self.ledger = RehearsalLedger()
        self._sink = sink
        self._clock = clock
        self._sessions = 0
        self.sink_failures = 0
        self._lock = threading.RLock()

    # -- internals ------------------------------------------------------
    def _emit(self, event: dict[str, Any]) -> None:
        if self._sink is None:
            return
        try:
            self._sink(event)
        except Exception:
            with self._lock:
                self.sink_failures += 1

    @staticmethod
    def _hypotheses(base: PreMortem,
                    probe_legs: Mapping[str, Callable[[], Any]],
                    ) -> HypothesisBoard:
        board = HypothesisBoard()
        by_mech: dict[str, Scenario] = {}
        for s in base.scenarios:
            cur = by_mech.get(s.mechanism)
            if cur is None or s.risk > cur.risk:
                by_mech[s.mechanism] = s
        for mech_name, s in sorted(by_mech.items(),
                                   key=lambda kv: -kv[1].risk)[:12]:
            mech = _MECH.get(mech_name)
            chain = (f"action traits {sorted(base.action.traits)[:4]}",
                     f"{mech_name} via {s.dimension}={s.value}",
                     "breaks " + ", ".join(s.breaks),
                     "user-visible harm / silent divergence")
            hyp = CausalHypothesis(
                mechanism=mech_name,
                story=mech.story if mech else s.story,
                chain=chain,
                prior=_clamp(s.likelihood, 0.01, 0.95),
                breaks=s.breaks,
                observables=(s.probe,),
                falsifier=(f"probe clean across surfaces/tenants: "
                           f"{s.probe}"),
                time_to_harm_s=_TIME_TO_HARM.get(s.value, 60.0),
                impact=s.impact)
            board.add(hyp, [ArmedProbe(
                name=f"probe:{mech_name}", mechanism=mech_name,
                description=s.probe, leg=probe_legs.get(mech_name),
                expected_if_true=s.story,
                falsifier=hyp.falsifier)])
        return board

    # -- the rehearsal ----------------------------------------------------
    def deep_pre_mortem(self, action: ActionSpec | str, *,
                        budget: int = 400,
                        guards_in_place: Iterable[str] = (),
                        capability: str | None = None,
                        deadline_s: float | None = None,
                        routes: Iterable[str] = (),
                        probe_legs: Mapping[str, Callable[[], Any]]
                        | None = None,
                        run_probes: bool = False,
                        probe_budget_s: float = 5.0,
                        sibling_limit: int = 25) -> DeepRehearsal:
        if isinstance(action, str):
            action = ActionSpec(action)
        guards = set(guards_in_place)
        base = self.engine.pre_mortem(action, budget=budget,
                                      guards_in_place=guards)
        # Unlikely-first: highest-impact unlikely + compositions are
        # forced in regardless of expected-risk rank.
        unlikely = sorted(
            (s for s in base.scenarios if s.unlikely or s.composed_with),
            key=lambda s: (-s.impact, -s.risk))[:10]
        board = self._hypotheses(base, probe_legs or {})
        probe_report = None
        if run_probes:
            probe_report = board.run_probes(budget_s=probe_budget_s)
        top_mech = (base.mitigations[0].mechanism
                    if base.mitigations else "silent_drop")
        siblings = sibling_hunt(
            IncidentSeed(top_mech,
                         surface=action.surfaces[0]
                         if action.surfaces else "",
                         tenant=action.tenants[0]
                         if action.tenants else "",
                         route=next(iter(routes), "")),
            surfaces=list(action.surfaces) + ["dm", "group",
                                              "new_surface_first_use"],
            tenants=list(action.tenants) + ["stranger", "new_tenant"],
            routes=list(routes),
            priors=self.engine.priors(), limit=sibling_limit)
        eta_key = action.fingerprint
        eta = self.eta_model.estimate(eta_key, traits=action.traits,
                                      deadline_s=deadline_s)
        alternatives = (self.planner.prepare(capability)
                        if capability else [])
        verified = [a for a in alternatives if a.verified]
        smap = self.system_map or SystemMap.from_action(action)
        blast = smap.blast_radius(
            ["action"] + [f"dependency:{d}"
                          for d in action.dependencies])
        # Verdict: hold only for unmitigated catastrophe with no
        # verified alternative; a verified fallback converts hold to
        # proceed_with_guards (improvisation is prepared, not hoped).
        if base.verdict == "hold" and not verified:
            verdict, reason = "hold", base.verdict_reason
        elif base.verdict == "hold" and verified:
            verdict = "proceed_with_guards"
            reason = (f"{base.verdict_reason}; verified alternative "
                      f"{verified[0].name!r} is prepared, so Devon "
                      "proceeds with the fallback armed")
        elif base.verdict == "proceed" and eta.deadline_miss_prob \
                and eta.deadline_miss_prob > 0.5:
            verdict = "proceed_with_guards"
            reason = (f"futures are covered but deadline miss risk is "
                      f"{eta.deadline_miss_prob:.0%}; start now or "
                      "renegotiate the deadline")
        else:
            verdict, reason = base.verdict, base.verdict_reason
        checklist: list[str] = []
        for m in base.mitigations[:4]:
            if m.mechanism not in guards:
                checklist.append(f"arm guard for {m.mechanism}: "
                                 f"{m.mitigation}")
        for s in unlikely[:3]:
            checklist.append(
                f"unlikely-but-severe {s.mechanism}"
                f"[{s.dimension}={s.value}] impact {s.impact:.2f}: "
                f"probe — {s.probe}")
        for sib in siblings[:3]:
            checklist.append(f"hunt sibling ({sib.axis}) "
                             f"{sib.mechanism} on "
                             f"{sib.surface or sib.tenant or sib.route}: "
                             f"{sib.check}")
        if capability and not verified:
            checklist.append(f"no verified alternative for "
                             f"{capability!r}: prepare one before "
                             "relying on improvisation")
        if probe_report is not None:
            checklist.append(
                f"probes ran: {sum(1 for r in probe_report.runs if r.status == 'ran')}"
                f", leading hypothesis {probe_report.leading}")
        with self._lock:
            self._sessions += 1
            session_id = f"rehearsal-{self._sessions}-{eta_key[:8]}"
        predicted = {h.mechanism: h.posterior for h in board.ranked()}
        self.ledger.record_prediction(session_id, predicted,
                                      eta_p50_s=eta.p50_s,
                                      action=action.description)
        rehearsal = DeepRehearsal(session_id, base, unlikely, board,
                                  siblings, eta, alternatives, blast,
                                  verdict, reason, checklist)
        self._emit({"event": "deep_pre_mortem",
                    "session_id": session_id, "verdict": verdict,
                    "action": action.description,
                    "eta_p50_s": eta.p50_s,
                    "unlikely_forced": len(unlikely)})
        return rehearsal

    # -- learning from lived reality ---------------------------------------
    def learn_outcome(self, session_id: str, *,
                      actual_mechanisms: Iterable[str] = (),
                      duration_s: float | None = None,
                      action: ActionSpec | str | None = None,
                      ) -> LearningReport:
        """Close the loop: score the rehearsal, boost engine priors
        for what actually bit (misses hardest), retrain ETA."""
        report = self.ledger.record_outcome(session_id,
                                            actual_mechanisms)
        for mech, boost in report.prior_boosts.items():
            self.engine.learn_incident(
                mech, weight=boost,
                detail=f"deep foresight {session_id}")
        if duration_s is not None and action is not None:
            spec = ActionSpec(action) if isinstance(action, str) \
                else action
            self.eta_model.observe(spec.fingerprint, duration_s)
        self._emit({"event": "rehearsal_outcome",
                    "session_id": session_id,
                    "hits": report.hits, "misses": report.misses,
                    "brier": report.brier})
        return report

    def execute_with_foresight(self, capability: str,
                               primary: Callable[[], Any], **kw: Any
                               ) -> ExecutionReport:
        report = self.planner.execute(capability, primary, **kw)
        self._emit({"event": "improvised_execution",
                    "capability": capability, "status": report.status,
                    "route_used": report.route_used})
        return report

    # -- state / health ------------------------------------------------------
    def export_state(self) -> dict[str, Any]:
        return {"eta": self.eta_model.export_state(),
                "routes": self.planner.export_state(),
                "ledger": self.ledger.export_state(),
                "priors": self.engine.priors(),
                "sessions": self._sessions}

    def import_state(self, state: Mapping[str, Any]) -> None:
        self.eta_model.import_state(state.get("eta") or {})
        self.planner.import_state(state.get("routes") or {})
        self.ledger.import_state(state.get("ledger") or {})
        self.engine.import_priors(state.get("priors") or {})

    def status(self) -> dict[str, Any]:
        return {"name": self.name, "sessions": self._sessions,
                "sink_failures": self.sink_failures,
                "calibration": self.ledger.calibration(),
                "engine": self.engine.status()}

    def health(self) -> dict[str, Any]:
        st = self.status()
        return {"ok": True, "department": self.name, **st}
