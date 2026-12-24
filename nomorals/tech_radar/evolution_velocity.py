"""Evolution velocity, measured properly (wave 36, builder D).

Wave 17's :mod:`.velocity` answers "is the score moving?" from two
endpoints.  That is gameable and blind: endpoints hide a stall-then-
spike, an eased instrument fakes a rise, capability can climb while
assumptions rot and adoption lag grows — evolving on paper, decaying
in fact.  Stephanie's criterion stands: a system that stays where it
was built does not deserve to be called autonomous, and static is a
named regression, never silent.

This module measures velocity as a *vector*, over the whole series:

* **difficulty-adjusted capability slope** — least-squares over all
  samples (not endpoints), with each score adjusted by the
  instrument difficulty that produced it, so adding harder missions
  at a flat mean counts as growth and easing the instrument to fake
  a rise is flagged by name (``instrument_eased``);
* **acceleration** — second-half slope minus first-half slope:
  evolution that is itself speeding up or dying out;
* **foresight slope** — is anticipation (held-out top-10 recall)
  improving, or only the headline score?
* **decay signals** — stale-assumption trend and tech-adoption lag
  trend; capability up + decay up is ``evolving_but_decaying``,
  named, with the retiring/adopting action attached;
* **self-change health** — gate pass rate and rollback-simulation
  success rate: a system proposing changes it cannot safely undo is
  not evolving, it is gambling;
* **forecasts** — days to a capability target at the current slope,
  the slope required to hit it by a deadline, and the date
  ``static_regression`` trips if nothing improves.

Inputs are plain sample dicts/dataclasses injected by the caller;
:func:`velocity_from_ladder_entries` adapts capability-ladder ledger
entries (duck-typed, no upward import) using mission count as the
difficulty proxy.  Velocity never raises the claim ceiling: it
measures movement of verified local slices until live proof passes.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from typing import Any, Mapping, Sequence

from .velocity import PRINCIPLE, evolution_velocity

__all__ = ["VelocitySample", "evolution_velocity_report",
           "velocity_from_ladder_entries"]

_DAY = 86400.0
_EPS = 1e-9


@dataclass(frozen=True)
class VelocitySample:
    """One dated measurement.  ``difficulty`` is the instrument's
    hardness relative to the first sample (1.0 = same instrument;
    harder missions / stricter held-out set ⇒ > 1)."""
    at: float
    capability: float
    difficulty: float = 1.0
    foresight: float | None = None        # held-out top-10 recall
    stale_assumptions: int | None = None
    adoption_lag_days: float | None = None
    gate_pass_rate: float | None = None
    rollback_success_rate: float | None = None
    department: str = ""

    @property
    def adjusted(self) -> float:
        return self.capability * self.difficulty

    @classmethod
    def from_mapping(cls, row: Mapping[str, Any]) -> "VelocitySample":
        return cls(
            at=float(row["at"]),
            capability=float(row.get("capability", row.get("score", 0.0))),
            difficulty=float(row.get("difficulty", 1.0)),
            foresight=row.get("foresight"),
            stale_assumptions=row.get("stale_assumptions"),
            adoption_lag_days=row.get("adoption_lag_days"),
            gate_pass_rate=row.get("gate_pass_rate"),
            rollback_success_rate=row.get("rollback_success_rate"),
            department=str(row.get("department", "")))


def _slope(points: Sequence[tuple[float, float]]) -> float | None:
    """Least-squares slope per day; None when unmeasurable."""
    if len(points) < 2:
        return None
    xs = [p[0] / _DAY for p in points]
    ys = [p[1] for p in points]
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    denom = sum((x - mx) ** 2 for x in xs)
    if denom <= _EPS:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / denom


def _series(samples: Sequence[VelocitySample], attr: str,
            ) -> list[tuple[float, float]]:
    return [(s.at, float(getattr(s, attr))) for s in samples
            if getattr(s, attr) is not None]


def _round(value: float | None, digits: int = 6) -> float | None:
    return None if value is None else round(value, digits)


def evolution_velocity_report(
        samples: Sequence[VelocitySample | Mapping[str, Any]], *,
        now: float | None = None, window_days: float = 14.0,
        target: float = 1.0, deadline: float | None = None,
        ) -> dict[str, Any]:
    """Full velocity vector + verdict over ``samples``.

    Verdicts: ``evolving`` | ``evolving_but_decaying`` |
    ``static_regression`` | ``regressing`` | ``no_improvement_yet`` |
    ``insufficient_history``.  Every verdict carries named reasons
    and next actions; a number without its cause is decoration."""
    if window_days <= 0:
        raise ValueError("window_days must be positive")
    pts = sorted(
        (s if isinstance(s, VelocitySample)
         else VelocitySample.from_mapping(s) for s in samples),
        key=lambda s: s.at)
    now = time.time() if now is None else float(now)
    reasons: list[str] = []
    actions: list[str] = []
    report: dict[str, Any] = {
        "principle": PRINCIPLE, "samples": len(pts),
        "window_days": window_days, "now": now,
        "claim_note": "velocity measures movement of verified local "
                      "slices; it never raises the claim ceiling",
    }
    if len(pts) < 2:
        report.update(verdict="insufficient_history",
                      capability_slope_per_day=None,
                      adjusted_slope_per_day=None, acceleration=None,
                      static_days=(round((now - pts[0].at) / _DAY, 4)
                                   if pts else None),
                      reasons=["fewer than two samples; evolution is "
                               "unproven, not assumed"],
                      next_actions=["record ladder/curriculum runs on "
                                    "a schedule so velocity has a "
                                    "history to measure"])
        return report

    first, last = pts[0], pts[-1]
    elapsed_days = (last.at - first.at) / _DAY
    raw_slope = _slope([(s.at, s.capability) for s in pts])
    adj_slope = _slope([(s.at, s.adjusted) for s in pts])
    # Acceleration: does the second half move faster than the first?
    mid = len(pts) // 2
    first_half = _slope([(s.at, s.adjusted) for s in pts[:mid + 1]])
    second_half = _slope([(s.at, s.adjusted) for s in pts[mid:]])
    acceleration = (second_half - first_half
                    if first_half is not None and second_half is not None
                    else None)

    instrument_eased = last.difficulty < first.difficulty - _EPS
    if instrument_eased:
        reasons.append(
            f"instrument_eased: difficulty {first.difficulty} -> "
            f"{last.difficulty}; raw rise is discounted, verdict uses "
            "difficulty-adjusted slope")
    if last.difficulty > first.difficulty + _EPS:
        reasons.append(
            f"instrument hardened {first.difficulty} -> "
            f"{last.difficulty}; flat raw score on a harder "
            "instrument is growth")

    # Static detection on adjusted capability (improvement = adjusted
    # score exceeds every previous sample, not just the prior one).
    best = pts[0].adjusted
    last_improvement_at: float | None = None
    improvements = 0
    for s in pts[1:]:
        if s.adjusted > best + _EPS:
            best = s.adjusted
            last_improvement_at = s.at
            improvements += 1
    static_since = last_improvement_at or first.at
    static_days = max(0.0, (now - static_since) / _DAY)
    improved_in_window = (last_improvement_at is not None
                          and last_improvement_at
                          > now - window_days * _DAY)

    foresight_slope = _slope(_series(pts, "foresight"))
    stale_series = _series(pts, "stale_assumptions")
    stale_slope = _slope(stale_series)
    stale_latest = stale_series[-1][1] if stale_series else None
    lag_series = _series(pts, "adoption_lag_days")
    lag_slope = _slope(lag_series)
    lag_latest = lag_series[-1][1] if lag_series else None
    gate_series = _series(pts, "gate_pass_rate")
    rollback_series = _series(pts, "rollback_success_rate")

    decaying = False
    if stale_slope is not None and stale_slope > _EPS:
        decaying = True
        reasons.append(
            f"stale assumptions rising ({stale_slope:+.3f}/day, now "
            f"{stale_latest:g}); assumptions decay faster than they "
            "are retired")
        actions.append("audit and retire stale assumptions via "
                       "tech radar")
    elif stale_latest:
        actions.append(f"{stale_latest:g} stale assumption(s) still open")
    if lag_latest is not None and lag_latest > window_days:
        decaying = True
        reasons.append(
            f"mean tech-adoption lag {lag_latest:g} days exceeds the "
            f"{window_days:g}-day window")
        actions.append("adopt or explicitly reject pending tech "
                       "signals; lag beyond the window is standing still")
    if lag_slope is not None and lag_slope > _EPS and lag_latest:
        decaying = True
        reasons.append(f"adoption lag growing ({lag_slope:+.3f} "
                       "days/day)")
    if rollback_series and rollback_series[-1][1] < 1.0:
        decaying = True
        reasons.append(
            f"rollback simulation success "
            f"{rollback_series[-1][1]:.3f} < 1.0; self-changes are "
            "not proven undoable")
        actions.append("fix rollback restore for the named residual "
                       "keys before further self-changes")
    if foresight_slope is not None and foresight_slope < -_EPS:
        decaying = True
        reasons.append(
            f"foresight (held-out top-10 recall) falling "
            f"({foresight_slope:+.4f}/day) while capability moves; "
            "anticipation is being traded away")
        actions.append("run generated-curriculum cycles targeted at "
                       "the missed mechanisms")

    if adj_slope is not None and adj_slope < -_EPS:
        verdict = "regressing"
        reasons.append(f"difficulty-adjusted capability falling "
                       f"({adj_slope:+.4f}/day)")
        actions.append("fix the regression root cause; do not edit "
                       "history or ease the instrument to move the "
                       "number")
    elif improved_in_window and adj_slope and adj_slope > _EPS:
        verdict = "evolving_but_decaying" if decaying else "evolving"
        reasons.append("adjusted capability improving inside the "
                       "window")
    elif (now - first.at) / _DAY >= window_days:
        verdict = "static_regression"
        reasons.append(
            f"no adjusted improvement for {static_days:.2f} days "
            f"(window {window_days:g}): a static system is a "
            "regression, named — not silent")
        actions.append("propose self-changes through the eval gate / "
                       "add harder missions and record a new run")
    else:
        verdict = "no_improvement_yet"
        reasons.append(
            f"no improvement yet, but history spans "
            f"{(now - first.at) / _DAY:.2f} of {window_days:g} window "
            "days; static_regression trips at the projected date")
    if acceleration is not None and acceleration < -_EPS \
            and verdict.startswith("evolving"):
        reasons.append(f"evolution decelerating "
                       f"(acceleration {acceleration:+.5f}/day²); "
                       "the next improvement is not guaranteed by "
                       "the last one")

    # Forecasts at the current adjusted slope.
    days_to_target = None
    if adj_slope and adj_slope > _EPS and last.adjusted < target:
        days_to_target = round((target - last.adjusted) / adj_slope, 2)
    elif last.adjusted >= target:
        days_to_target = 0.0
    required_slope = None
    if deadline is not None and deadline > now:
        required_slope = _round(
            max(0.0, target - last.adjusted)
            / ((deadline - now) / _DAY))

    # Per-department velocity: the whole can evolve while a
    # department rots; name it.
    departments: dict[str, Any] = {}
    for dept in sorted({s.department for s in pts if s.department}):
        sub = [replace(s, department="") for s in pts
               if s.department == dept]
        if len(sub) >= 2:
            departments[dept] = {
                k: evolution_velocity_report(
                    sub, now=now, window_days=window_days,
                    target=target)[k]
                for k in ("verdict", "adjusted_slope_per_day",
                          "static_days")}

    legacy = evolution_velocity(
        [{"at": s.at, "score": s.capability} for s in pts],
        stale_assumptions=int(stale_latest or 0),
        adoption_lags_days=[v for _, v in lag_series], now=now)
    report.update(
        verdict=verdict,
        elapsed_days=round(elapsed_days, 4),
        capability_first=first.capability,
        capability_latest=last.capability,
        capability_slope_per_day=_round(raw_slope),
        adjusted_first=round(first.adjusted, 4),
        adjusted_latest=round(last.adjusted, 4),
        adjusted_slope_per_day=_round(adj_slope),
        acceleration_per_day2=_round(acceleration),
        difficulty_first=first.difficulty,
        difficulty_latest=last.difficulty,
        instrument_eased=instrument_eased,
        improvement_events=improvements,
        last_improvement_at=last_improvement_at,
        static_days=round(static_days, 4),
        static_regression_at=static_since + window_days * _DAY,
        foresight_slope_per_day=_round(foresight_slope),
        foresight_latest=(pts[-1].foresight),
        stale_assumptions_latest=stale_latest,
        stale_slope_per_day=_round(stale_slope),
        adoption_lag_days_latest=lag_latest,
        adoption_lag_slope_per_day=_round(lag_slope),
        gate_pass_rate_latest=(gate_series[-1][1]
                               if gate_series else None),
        rollback_success_rate_latest=(rollback_series[-1][1]
                                      if rollback_series else None),
        target=target, days_to_target=days_to_target,
        required_slope_per_day=required_slope,
        departments=departments,
        legacy_velocity=legacy.to_dict(),
        reasons=reasons, next_actions=actions)
    return report


def velocity_from_ladder_entries(
        entries: Sequence[Mapping[str, Any]], *,
        foresight_by_at: Mapping[float, float] | None = None,
        **kw: Any) -> dict[str, Any]:
    """Adapt capability-ladder ledger entries (``recorded_at``,
    ``capability_score``, ``missions_total``, ``stale_assumptions``,
    ``adoption_lag_days_mean``) into velocity samples.  Difficulty
    proxy = missions_total relative to the first entry, so a growing
    mission set hardens the instrument instead of faking a drop.
    Duck-typed: no import of the ladder package."""
    ordered = sorted(entries, key=lambda e: float(e["recorded_at"]))
    if not ordered:
        return evolution_velocity_report([], **kw)
    base_missions = float(ordered[0].get("missions_total") or 1) or 1.0
    samples = []
    for e in ordered:
        at = float(e["recorded_at"])
        samples.append(VelocitySample(
            at=at,
            capability=float(e.get("capability_score", 0.0)),
            difficulty=(float(e.get("missions_total") or base_missions)
                        / base_missions),
            foresight=(foresight_by_at or {}).get(at),
            stale_assumptions=e.get("stale_assumptions"),
            adoption_lag_days=e.get("adoption_lag_days_mean")))
    report = evolution_velocity_report(samples, **kw)
    report["source"] = "capability_ladder_ledger"
    report["claim_level"] = ordered[-1].get("claim_level",
                                            "local_slice_only")
    return report
