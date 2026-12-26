"""Evolution velocity: autonomy criterion (Stephanie, verbatim):
"A system that stays where it was built at and calls itself
autonomous doesn't even deserve been called a system not to talk
of autonomy."  Static = regression.  Measures capability delta
over time, stale assumptions, and tech adoption lag."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

PRINCIPLE = ("A system that stays where it was built at and calls "
             "itself autonomous doesn't even deserve been called a "
             "system not to talk of autonomy.")

@dataclass(frozen=True)
class EvolutionVelocity:
    capability_delta_per_day: float
    stale_assumptions: int
    adoption_lag_days: float | None
    static_days: float
    verdict: str  # evolving | static_regression | regressing
    def to_dict(self) -> dict[str, Any]:
        return {"principle": PRINCIPLE,
                "capability_delta_per_day": self.capability_delta_per_day,
                "stale_assumptions": self.stale_assumptions,
                "adoption_lag_days": self.adoption_lag_days,
                "static_days": self.static_days, "verdict": self.verdict}

def evolution_velocity(samples: Sequence[Mapping[str, Any]], *,
                       stale_assumptions: int = 0,
                       adoption_lags_days: Sequence[float] = (),
                       now: float | None = None) -> EvolutionVelocity:
    """samples: [{at: epoch, score: capability}] chronological."""
    pts = sorted((float(s["at"]), float(s["score"])) for s in samples)
    if len(pts) < 2:
        return EvolutionVelocity(0.0, stale_assumptions, None, 0.0,
                                 "static_regression")
    span_days = max((pts[-1][0] - pts[0][0]) / 86400.0, 1e-9)
    delta = (pts[-1][1] - pts[0][1]) / span_days
    last_change = pts[0][0]
    for (t0, s0), (t1, s1) in zip(pts, pts[1:]):
        if s1 != s0:
            last_change = t1
    end = now if now is not None else pts[-1][0]
    static = max(0.0, (end - last_change) / 86400.0)
    lag = (sum(adoption_lags_days) / len(adoption_lags_days)
           if adoption_lags_days else None)
    verdict = ("regressing" if delta < 0 else
               "evolving" if delta > 0 and static < 30 else
               "static_regression")
    return EvolutionVelocity(round(delta, 6), int(stale_assumptions),
                             lag, round(static, 3), verdict)
