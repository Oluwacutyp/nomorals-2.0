"""A/B attractiveness + fun-mechanics evaluation (Wave 32).

Assignment is deterministic (hash of experiment+tenant+user) so a
person never flickers between looks.  Winners are declared only
with enough sample AND statistical separation AND accessibility
guardrails intact — a prettier variant that excludes people loses.
Fun is evaluated on evidence (return, completion, delight hits,
complaints), never on vibes."""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field

__all__ = ["Variant", "Experiment", "assign", "wilson_interval",
           "two_proportion_z", "evaluate_fun", "attractiveness_score"]


@dataclass(frozen=True)
class Variant:
    name: str
    weight: float = 1.0
    a11y_score: float = 100.0     # guardrail input (audit score)
    params: tuple[tuple[str, str], ...] = ()


@dataclass
class Experiment:
    name: str
    variants: tuple[Variant, ...]
    min_sample_per_variant: int = 100
    a11y_floor: float = 80.0
    _events: dict[str, dict[str, int]] = field(default_factory=dict)

    def __post_init__(self):
        if len(self.variants) < 2:
            raise ValueError("an experiment needs >=2 variants")
        if any(v.weight <= 0 for v in self.variants):
            raise ValueError("variant weights must be positive")
        for v in self.variants:
            self._events[v.name] = {"exposures": 0, "conversions": 0,
                                    "complaints": 0}

    def assign(self, tenant: str, user: str) -> Variant:
        return assign(self, tenant, user)

    def record(self, variant: str, event: str, n: int = 1) -> None:
        if variant not in self._events:
            raise ValueError(f"unknown variant {variant!r}")
        if event not in ("exposures", "conversions", "complaints"):
            raise ValueError(f"unknown event {event!r}")
        self._events[variant][event] += int(n)

    def report(self) -> dict:
        rows = {}
        for v in self.variants:
            e = self._events[v.name]
            rate = e["conversions"] / e["exposures"] if e["exposures"] else 0.0
            lo, hi = wilson_interval(e["conversions"], e["exposures"])
            rows[v.name] = {**e, "rate": round(rate, 4),
                            "ci95": [round(lo, 4), round(hi, 4)],
                            "a11y_score": v.a11y_score,
                            "guardrail_ok": v.a11y_score >= self.a11y_floor}
        winner, reason = self._winner(rows)
        return {"experiment": self.name, "variants": rows,
                "winner": winner, "reason": reason}

    def _winner(self, rows: dict) -> tuple[str | None, str]:
        eligible = [n for n, r in rows.items() if r["guardrail_ok"]]
        if not eligible:
            return None, "all variants breach the accessibility floor"
        if any(rows[n]["exposures"] < self.min_sample_per_variant
               for n in eligible):
            return None, (f"under-powered: need "
                          f"{self.min_sample_per_variant} exposures/variant")
        if len(eligible) == 1:
            return eligible[0], "only variant inside the accessibility floor"
        ranked = sorted(eligible, key=lambda n: rows[n]["rate"], reverse=True)
        top, second = ranked[0], ranked[1]
        z = two_proportion_z(rows[top]["conversions"], rows[top]["exposures"],
                             rows[second]["conversions"], rows[second]["exposures"])
        if abs(z) < 1.96:
            return None, f"no significant separation yet (z={z:.2f})"
        if rows[top]["complaints"] > rows[second]["complaints"] * 2 + 5:
            return None, "leader wins clicks but doubles complaints; held"
        return top, f"significant (z={z:.2f}), guardrails intact"


def assign(exp: Experiment, tenant: str, user: str) -> Variant:
    digest = hashlib.sha256(
        f"{exp.name}\x00{tenant}\x00{user}".encode()).digest()
    unit = int.from_bytes(digest[:8], "big") / 2**64
    total = sum(v.weight for v in exp.variants)
    acc = 0.0
    for v in exp.variants:
        acc += v.weight / total
        if unit < acc:
            return v
    return exp.variants[-1]


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n <= 0:
        return (0.0, 1.0)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def two_proportion_z(s1: int, n1: int, s2: int, n2: int) -> float:
    if n1 <= 0 or n2 <= 0:
        return 0.0
    p1, p2 = s1 / n1, s2 / n2
    p = (s1 + s2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    return 0.0 if se == 0 else (p1 - p2) / se


def attractiveness_score(*, conversion_rate: float, dwell_s: float,
                         shares_per_100: float, complaints_per_100: float,
                         a11y_score: float) -> float:
    """0..100 composite; accessibility is a multiplier, not a garnish."""
    base = (min(1.0, conversion_rate / 0.30) * 40
            + min(1.0, dwell_s / 30) * 25
            + min(1.0, shares_per_100 / 5) * 20
            + max(0.0, 1 - complaints_per_100 / 5) * 15)
    return round(base * (0.5 + 0.5 * max(0.0, min(100.0, a11y_score)) / 100), 2)


def evaluate_fun(*, participants: int, returned_next_day: int,
                 completed: int, delight_hits: int,
                 complaints: int) -> dict:
    """Fun-mechanics eval: return + completion + delight, complaints
    as a brake.  Verdicts name the evidence, never just a number."""
    if participants <= 0:
        return {"score": 0.0, "verdict": "no participants; no claim",
                "rates": {}}
    ret = returned_next_day / participants
    comp = completed / participants
    delight = min(1.0, delight_hits / participants)
    complaint_rate = complaints / participants
    score = round(100 * (0.4 * ret + 0.35 * comp + 0.25 * delight)
                  * max(0.0, 1 - 2 * complaint_rate), 2)
    verdict = ("keep and expand" if score >= 60 else
               "keep, tune the loop" if score >= 35 else
               "redesign: fun is not landing")
    return {"score": score, "verdict": verdict,
            "rates": {"return": round(ret, 4), "completion": round(comp, 4),
                      "delight_per_person": round(delight, 4),
                      "complaints": round(complaint_rate, 4)}}
