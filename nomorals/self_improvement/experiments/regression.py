"""Regression department: forgetting guard + canary decisions.

Training on new data can silently destroy old capability
(catastrophic forgetting).  This department owns the guard: a
:class:`RegressionSuite` of golden cases with baseline scores,
per-case tolerance and weight; candidate evaluation that reports
per-case deltas, a weighted forgetting index, and an honest
verdict — ``pass``, ``regress``, or ``unverified`` when cases are
missing (missing evidence is never a pass).  On top sits the
canary decision: promote / hold / rollback from measured
candidate-vs-champion evidence, with owner force preserved and
recorded as force, never as a measured win.

Suites persist as schema-versioned JSON (atomic write); a
corrupt suite file is quarantined and reported, never silently
treated as an empty (passing) suite.
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

__all__ = [
    "SUITE_SCHEMA",
    "CanaryDecision",
    "GoldenCase",
    "RegressionReport",
    "RegressionSuite",
    "canary_decision",
]

SUITE_SCHEMA = 1


def _record(action: str, success: bool, *, detail: str = "",
            status: Optional[str] = None) -> None:
    """Department-learning hook, fail-open, true labels."""
    try:
        from ..department import record_outcome

        record_outcome("self_improvement", action, success,
                       detail=detail, status=status)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass


@dataclass
class GoldenCase:
    """One golden capability case with its baseline truth."""

    name: str
    baseline: float
    category: str = "general"
    tolerance: float = 0.02
    weight: float = 1.0
    maximize: bool = True

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable case."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "GoldenCase":
        """Rebuild from a stored record, tolerating extra keys."""
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class RegressionReport:
    """Candidate-vs-baseline verdict with per-case evidence."""

    verdict: str  # pass | regress | unverified
    cases: list[dict[str, Any]] = field(default_factory=list)
    forgetting_index: float = 0.0
    weighted_delta: float = 0.0
    missing: list[str] = field(default_factory=list)
    regressed: list[str] = field(default_factory=list)
    improved: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True only on a measured pass."""
        return self.verdict == "pass"

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable report."""
        return {"verdict": self.verdict, "ok": self.ok,
                "cases": self.cases,
                "forgetting_index": round(self.forgetting_index, 4),
                "weighted_delta": round(self.weighted_delta, 4),
                "missing": self.missing,
                "regressed": self.regressed,
                "improved": self.improved}


class RegressionSuite:
    """Golden-case suite: evaluate, persist, update baselines."""

    def __init__(self, cases: Sequence[GoldenCase] = ()) -> None:
        self._lock = threading.Lock()
        self._cases: dict[str, GoldenCase] = {}
        self.recovery: list[str] = []
        for case in cases:
            self.add(case)

    def add(self, case: GoldenCase) -> GoldenCase:
        """Add/replace a golden case."""
        with self._lock:
            self._cases[case.name] = case
        return case

    def cases(self) -> list[GoldenCase]:
        """All cases, name order."""
        with self._lock:
            return [self._cases[k] for k in sorted(self._cases)]

    def evaluate(self, scores: Mapping[str, float]
                 ) -> RegressionReport:
        """Grade candidate scores against baselines, honestly.

        Missing cases -> ``unverified`` (never pass).  A case
        regresses when it falls beyond tolerance in the bad
        direction; the forgetting index is the weighted mean of
        beyond-tolerance losses.
        """
        report = RegressionReport(verdict="pass")
        total_weight = 0.0
        weighted_delta = 0.0
        forgetting = 0.0
        for case in self.cases():
            if case.name not in scores:
                report.missing.append(case.name)
                report.cases.append(
                    {"name": case.name, "category": case.category,
                     "baseline": case.baseline, "candidate": None,
                     "delta": None, "verdict": "missing"})
                continue
            candidate = float(scores[case.name])
            delta = candidate - case.baseline
            if not case.maximize:
                delta = -delta
            total_weight += case.weight
            weighted_delta += delta * case.weight
            if delta < -case.tolerance:
                verdict = "regress"
                report.regressed.append(case.name)
                forgetting += (-delta - case.tolerance) * case.weight
            elif delta > case.tolerance:
                verdict = "improved"
                report.improved.append(case.name)
            else:
                verdict = "hold"
            report.cases.append(
                {"name": case.name, "category": case.category,
                 "baseline": case.baseline, "candidate": candidate,
                 "delta": round(delta, 4), "verdict": verdict})
        if total_weight:
            report.weighted_delta = weighted_delta / total_weight
            report.forgetting_index = forgetting / total_weight
        if report.missing or not self._cases:
            report.verdict = "unverified"
        elif report.regressed:
            report.verdict = "regress"
        else:
            report.verdict = "pass"
        _record("regression_evaluate", report.ok,
                detail=f"verdict={report.verdict} "
                       f"regressed={report.regressed} "
                       f"missing={report.missing}",
                status=None if report.verdict != "unverified"
                else "errored")
        return report

    def update_baselines(self, scores: Mapping[str, float], *,
                         only_improved: bool = True) -> list[str]:
        """Ratchet baselines up to measured candidate scores.

        With ``only_improved`` a baseline never moves down — the
        suite remembers the best the system has demonstrably
        done, so forgetting stays visible.
        """
        changed: list[str] = []
        with self._lock:
            for name, case in self._cases.items():
                if name not in scores:
                    continue
                candidate = float(scores[name])
                better = (candidate > case.baseline
                          if case.maximize
                          else candidate < case.baseline)
                if better or not only_improved:
                    case.baseline = candidate
                    changed.append(name)
        return changed

    # -- persistence ----------------------------------------------------
    def save(self, path: str | Path) -> Path:
        """Atomic schema-versioned JSON save."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema": SUITE_SCHEMA,
                   "cases": [c.to_dict() for c in self.cases()]}
        tmp = target.with_name(f"{target.name}.tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True),
                       encoding="utf-8")
        os.replace(tmp, target)
        return target

    @classmethod
    def load(cls, path: str | Path) -> "RegressionSuite":
        """Load a suite; corrupt files quarantine + report."""
        target = Path(path)
        suite = cls()
        if not target.exists():
            suite.recovery.append(f"no suite at {target}; empty "
                                  f"(unverified, never passing)")
            return suite
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            rows = raw["cases"] if isinstance(raw, dict) else raw
            for row in rows:
                suite.add(GoldenCase.from_dict(row))
        except Exception as exc:  # noqa: BLE001 — reported recovery
            quarantine = target.with_name(
                f"{target.name}.corrupt-{int(time.time())}")
            try:
                target.rename(quarantine)
            except OSError:
                pass
            suite.recovery.append(
                f"corrupt suite quarantined to {quarantine.name}: "
                f"{type(exc).__name__}: {exc}")
            _record("regression_suite_recover", False,
                    detail=suite.recovery[-1], status="errored")
        return suite

    def stats(self) -> dict[str, Any]:
        """Suite status: cases by category, recovery."""
        categories: dict[str, int] = {}
        for case in self.cases():
            categories[case.category] = \
                categories.get(case.category, 0) + 1
        return {"cases": len(self._cases),
                "categories": categories,
                "recovery": list(self.recovery)}


@dataclass
class CanaryDecision:
    """Promote / hold / rollback with its evidence and force flag."""

    decision: str  # promote | hold | rollback
    reason: str
    forced: bool = False
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable decision."""
        return {"decision": self.decision, "reason": self.reason,
                "forced": self.forced, "evidence": self.evidence}


def canary_decision(report: RegressionReport, *,
                    candidate_score: Optional[float] = None,
                    champion_score: Optional[float] = None,
                    min_delta: float = 0.0,
                    owner_force: bool = False) -> CanaryDecision:
    """Decide a canary promotion from measured evidence only.

    Regression -> rollback.  Unverified -> hold (never promote on
    missing evidence).  Measured pass with candidate at least
    ``min_delta`` above champion -> promote; otherwise hold.
    ``owner_force`` promotes regardless and is recorded as force.
    """
    evidence = {"regression_verdict": report.verdict,
                "forgetting_index": report.forgetting_index,
                "candidate_score": candidate_score,
                "champion_score": champion_score,
                "min_delta": min_delta}
    if owner_force:
        decision = CanaryDecision(
            "promote", "owner force (recorded, not a measured win)",
            forced=True, evidence=evidence)
    elif report.verdict == "regress":
        decision = CanaryDecision(
            "rollback",
            f"regression on {report.regressed}; forgetting "
            f"index {report.forgetting_index:.4f}",
            evidence=evidence)
    elif report.verdict == "unverified":
        decision = CanaryDecision(
            "hold", f"unverified: missing {report.missing}; "
                    f"missing evidence never promotes",
            evidence=evidence)
    elif candidate_score is None or champion_score is None:
        decision = CanaryDecision(
            "hold", "no measured candidate/champion score",
            evidence=evidence)
    elif candidate_score - champion_score >= min_delta:
        decision = CanaryDecision(
            "promote",
            f"measured delta {candidate_score - champion_score:.4f} "
            f">= {min_delta} with regression pass",
            evidence=evidence)
    else:
        decision = CanaryDecision(
            "hold",
            f"measured delta {candidate_score - champion_score:.4f} "
            f"< {min_delta}",
            evidence=evidence)
    _record("canary_decision", decision.decision == "promote"
            and not decision.forced,
            detail=f"{decision.decision}: {decision.reason}",
            status="denied" if decision.forced else None)
    return decision
