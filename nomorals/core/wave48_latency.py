"""Wave 48 latency department: 31ms-class ping, never a timeout weakness.

Stephanie's bar, in one department: Devon answers ``/ping`` in the
31ms class — and a timeout is never where a request goes to die.
Those two halves are the same discipline.  A fast ping is not a
lucky number printed in a reply; it is a *budget* every stage is
measured against, honestly, with the uncontrollable part (platform
transit) named separately from the part Devon owns (queue wait +
processing + compose).  And when a call runs long, the answer is
never "wait longer" and never a bare ``TimeoutError`` handed to the
user: the deadline is a signal to switch strategy — hedge to
another route, fall back with the degradation disclosed, shed
background work, escalate — while the root cause is classified from
stage evidence so the fix lands on the queue, the provider tail, or
the lock, not on a bigger timeout number.

What lives here:

* **Latency budget** — :class:`LatencyBudget`, one monotonic
  deadline propagated to every child call (remaining-ms headers for
  cross-process hops), with per-stage allocations.  A child can
  never outlive its parent: slices are capped by what is left.
* **Honest ping breakdown** — :class:`PingBreakdown` over the real
  stamps the runtime already takes (platform arrival,
  ``meta['received_at']``, ``meta['process_at']``, compose, sent
  handoff).  A missing stamp renders as *not stamped*, a negative
  segment renders as clock skew — nothing is estimated, clamped, or
  invented to make the number pretty.  The verdict judges only the
  controllable segment against the 31ms-class target.
* **Deadline-aware lanes** — :class:`DeadlineLaneQueue`: interactive
  work first (the owner never waits behind background), earliest
  deadline first inside a lane, aging so nothing starves, admission
  assessment that predicts a miss *before* it happens, and a worker
  plan that shows which jobs land late while there is still time to
  hedge or shed.  Shedding touches background/idle only, is always
  disclosed, and interactive/standard work is never dropped.
* **Hedged requests** — :func:`hedged_call` / :func:`ahedged_call`
  race *different routes* (unlike ``core.retry.HedgingPolicy``,
  which duplicates one call): the second route launches only after
  an adaptive hedge delay derived from measured route latency
  (:class:`RouteLatencyTracker`), first success wins, losers get a
  cooperative :class:`CancellationToken`, and every attempt lands in
  a ledger.  Hedging a non-idempotent call without an idempotency
  key is refused before anything launches.
* **No-timeout-weakness execution** — :func:`run_deadline_aware`
  turns deadline expiry into a strategy switch (next route, then a
  disclosed fallback/cache value) and returns an outcome envelope
  naming the source and whether it is degraded.  Only when every
  route *and* the fallback fail does it raise, carrying the full
  ledger — a timeout alone is never the final answer.
* **Timeout root-fix audit** — :func:`audit_source` /
  :func:`audit_tree` statically hunt the shapes that *cause*
  timeouts: unbounded waits (network/subprocess/future calls with
  no timeout), explicit ``timeout=None``, oversized timeouts that
  hide a hang for ten minutes, swallowed timeout exceptions,
  blocking sleeps inside ``async def``, and retry loops with no
  deadline.  Every finding's remediation is a root fix (propagate a
  budget, hedge, fall back, instrument) — never a larger number.
  :func:`classify_timeout_incident` does the same for a live
  incident from its stage timings.
* **Profile-aware, capability-invariant** —
  :func:`profile_latency_tuning` adapts widths (hedge parallelism,
  lane widths) to termux…workstation and live pressure, while the
  ping target, budget discipline, and capability dict are identical
  on every profile.  A small machine schedules smarter; it does not
  get a slower ping target or a lesser Devon.

Layering: core (L1), stdlib only, imports nothing from ``nomorals``
— every layer may import this downward, and it can never form a
cycle.  Transports and clocks are injected; no network, no state on
disk, nothing sent from here.

Standalone: ``python -m nomorals.core.wave48_latency`` runs the
self-proof (synthetic stamps labelled synthetic, a real hedge race
against sleeping fake routes, a planted unbounded-wait audit, the
profile invariant table).
"""
from __future__ import annotations

import ast
import asyncio
import inspect
import math
import queue
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

__all__ = [
    "PING_TARGET_MS", "CAPABILITY_INVARIANTS", "KNOWN_PROFILES",
    "LatencyBudget", "DeadlineExceeded", "CancellationToken",
    "PingBreakdown", "ping_breakdown", "format_ms",
    "RollingLatency", "RouteLatencyTracker",
    "AttemptRecord", "HedgedResult", "hedged_call", "ahedged_call",
    "Outcome", "AllRoutesFailed", "run_deadline_aware",
    "LaneJob", "DeadlineLaneQueue", "LANES",
    "AuditFinding", "audit_source", "audit_tree", "audit_summary",
    "classify_timeout_incident",
    "profile_latency_tuning", "health", "qa_self_check", "main",
]

#: The ping class Stephanie holds Devon to: the controllable segment
#: (receipt → reply composed) lands inside this on a healthy system.
#: It is a target every stage is budgeted against, not a claim: the
#: breakdown reports the measured number beside it, win or lose.
PING_TARGET_MS = 31.0

#: Identical on every profile and under every pressure level.  Only
#: scheduling widths adapt; capability and the latency bar do not.
CAPABILITY_INVARIANTS: dict[str, Any] = {
    "ping_target_ms": PING_TARGET_MS,
    "deadline_propagation": True,
    "hedged_routes": True,
    "disclosed_fallback": True,
    "honest_ping_breakdown": True,
    "timeout_root_fix_audit": True,
    "interactive_lane_reserved": True,
}

KNOWN_PROFILES = ("termux", "mobile", "embedded", "vps", "pc",
                  "workstation")
LANES = ("interactive", "standard", "background", "idle")
_LANE_RANK = {name: i for i, name in enumerate(LANES)}


def format_ms(ms: float | None) -> str:
    """Human latency: ``31ms``, ``1.2s``, ``2.0m``; ``—`` if unknown."""
    if ms is None:
        return "—"
    if ms < 1000:
        return f"{ms:.0f}ms" if ms >= 10 else f"{ms:.1f}ms"
    if ms < 90_000:
        return f"{ms / 1000:.1f}s"
    return f"{ms / 60_000:.1f}m"


class DeadlineExceeded(Exception):
    """A budget expired.  Carries the evidence, not just the fact."""

    def __init__(self, label: str, *, budget_ms: float,
                 elapsed_ms: float, stage: str = "",
                 attempts: Sequence["AttemptRecord"] = ()) -> None:
        self.label = label
        self.budget_ms = budget_ms
        self.elapsed_ms = elapsed_ms
        self.stage = stage
        self.attempts = list(attempts)
        where = f" at {stage}" if stage else ""
        super().__init__(
            f"{label}: deadline {format_ms(budget_ms)} exceeded{where} "
            f"after {format_ms(elapsed_ms)} — switch strategy "
            f"(hedge/fallback/shed), do not wait longer")


class CancellationToken:
    """Cooperative cancellation handed to every hedged attempt.

    Threads cannot be killed; the honest contract is that a losing
    or expired attempt *checks* the token between steps and stops.
    The token also carries the idempotency key so duplicate routes
    present the same key downstream.
    """

    def __init__(self, *, idempotency_key: str | None = None) -> None:
        self._event = threading.Event()
        self.reason = ""
        self.idempotency_key = idempotency_key

    def cancel(self, reason: str = "") -> None:
        if not self._event.is_set():
            self.reason = reason
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise DeadlineExceeded(
                "attempt cancelled", budget_ms=0.0, elapsed_ms=0.0,
                stage=self.reason or "cancelled")


# ── latency budget ──────────────────────────────────────────────────

#: Default stage allocation fractions for a request budget.  Queue
#: wait is deliberately small: if work sits in a queue, that is the
#: bug to fix, not a stage to fund generously.
DEFAULT_ALLOCATIONS: dict[str, float] = {
    "queue": 0.10, "dispatch": 0.05, "provider": 0.65,
    "compose": 0.10, "send": 0.10,
}


@dataclass
class LatencyBudget:
    """One monotonic deadline, propagated; children never outlive it."""

    total_ms: float
    label: str = "request"
    allocations: Mapping[str, float] = field(
        default_factory=lambda: dict(DEFAULT_ALLOCATIONS))
    clock: Callable[[], float] = time.monotonic
    started_mono: float = field(default=0.0)
    parent_label: str = ""

    def __post_init__(self) -> None:
        if not (self.total_ms > 0) or math.isinf(self.total_ms):
            raise ValueError(
                f"budget must be a finite positive ms, got {self.total_ms!r}")
        if not self.started_mono:
            self.started_mono = self.clock()
        total_alloc = sum(self.allocations.values())
        if self.allocations and not (0 < total_alloc <= 1.0001):
            raise ValueError(
                f"allocations must sum to <=1, got {total_alloc:.3f}")

    # -- measurement -------------------------------------------------
    def elapsed_ms(self, now: float | None = None) -> float:
        return max(0.0, ((self.clock() if now is None else now)
                         - self.started_mono) * 1000.0)

    def remaining_ms(self, now: float | None = None) -> float:
        return self.total_ms - self.elapsed_ms(now)

    def expired(self, now: float | None = None) -> bool:
        return self.remaining_ms(now) <= 0

    @property
    def deadline_mono(self) -> float:
        return self.started_mono + self.total_ms / 1000.0

    # -- propagation -------------------------------------------------
    def child(self, *, fraction: float | None = None,
              cap_ms: float | None = None, label: str = "") -> "LatencyBudget":
        """A slice of what remains — never more than the parent has."""
        remaining = max(0.0, self.remaining_ms())
        slice_ms = remaining
        if fraction is not None:
            if not (0 < fraction <= 1):
                raise ValueError("fraction must be in (0, 1]")
            slice_ms = min(slice_ms, remaining * fraction)
        if cap_ms is not None:
            slice_ms = min(slice_ms, cap_ms)
        if slice_ms <= 0:
            raise DeadlineExceeded(
                self.label, budget_ms=self.total_ms,
                elapsed_ms=self.elapsed_ms(), stage=label or "child")
        return LatencyBudget(
            total_ms=slice_ms, label=label or self.label,
            allocations=self.allocations, clock=self.clock,
            parent_label=self.label)

    def stage_allowance_ms(self, stage: str) -> float | None:
        frac = self.allocations.get(stage)
        return None if frac is None else self.total_ms * frac

    def stage_verdict(self, stage: str, spent_ms: float) -> dict[str, Any]:
        allowance = self.stage_allowance_ms(stage)
        return {
            "stage": stage, "spent_ms": round(spent_ms, 3),
            "allowance_ms": (None if allowance is None
                             else round(allowance, 3)),
            "within": (None if allowance is None
                       else spent_ms <= allowance),
            "over_by_ms": (0.0 if allowance is None
                           else round(max(0.0, spent_ms - allowance), 3)),
        }

    def headers(self) -> dict[str, str]:
        """Cross-process propagation: remaining time, not a raw
        monotonic stamp (meaningless in another process)."""
        return {"x-deadline-remaining-ms":
                f"{max(0.0, self.remaining_ms()):.1f}",
                "x-deadline-label": self.label}

    @classmethod
    def from_headers(cls, headers: Mapping[str, str], *,
                     cap_ms: float, label: str = "request",
                     clock: Callable[[], float] = time.monotonic,
                     ) -> "LatencyBudget":
        """Rebuild a budget from a peer's remaining-ms header, capped
        by local policy so a peer cannot grant itself forever."""
        raw = headers.get("x-deadline-remaining-ms")
        try:
            remaining = float(raw) if raw is not None else cap_ms
        except (TypeError, ValueError):
            remaining = cap_ms
        total = min(cap_ms, remaining)
        if total <= 0:
            raise DeadlineExceeded(label, budget_ms=cap_ms,
                                   elapsed_ms=cap_ms, stage="propagated")
        return cls(total_ms=total, label=label, clock=clock)

    def check(self, stage: str = "") -> float:
        """Remaining ms, or raise with evidence.  Callers switch
        strategy on the raise; nobody catches-and-continues."""
        remaining = self.remaining_ms()
        if remaining <= 0:
            raise DeadlineExceeded(self.label, budget_ms=self.total_ms,
                                   elapsed_ms=self.elapsed_ms(),
                                   stage=stage)
        return remaining

    def to_dict(self) -> dict[str, Any]:
        return {"label": self.label, "total_ms": self.total_ms,
                "elapsed_ms": round(self.elapsed_ms(), 3),
                "remaining_ms": round(self.remaining_ms(), 3),
                "expired": self.expired(),
                "parent_label": self.parent_label}


# ── honest ping breakdown ───────────────────────────────────────────

@dataclass(frozen=True)
class PingBreakdown:
    """The life of one /ping, from real stamps only.

    Stamps are epoch seconds (the runtime's existing stamps) or
    ``None`` when a stage was never stamped.  Segments with a
    missing endpoint are ``None`` — unmeasurable, said plainly.  A
    negative segment is clock skew between the platform clock and
    ours; it is reported as skew, never clamped to zero to flatter
    the total.  The verdict judges the *controllable* segment
    (receipt → composed: queue + processing + compose) against the
    31ms-class target; platform transit is shown but never counted
    for or against Devon.
    """

    arrived: float | None = None       # platform stamp
    received: float | None = None      # meta['received_at']
    process_at: float | None = None    # meta['process_at']
    composed_at: float | None = None   # reply built
    sent_at: float | None = None       # handed to platform
    target_ms: float = PING_TARGET_MS
    platform: str = ""

    def _segment(self, a: float | None, b: float | None) -> float | None:
        if a is None or b is None:
            return None
        return (b - a) * 1000.0

    @property
    def segments(self) -> dict[str, float | None]:
        return {
            "transit": self._segment(self.arrived, self.received),
            "queue": self._segment(self.received, self.process_at),
            "process": self._segment(self.process_at, self.composed_at),
            "send_handoff": self._segment(self.composed_at, self.sent_at),
        }

    @property
    def controllable_ms(self) -> float | None:
        return self._segment(self.received, self.composed_at)

    @property
    def total_ms(self) -> float | None:
        end = self.sent_at if self.sent_at is not None else self.composed_at
        return self._segment(self.arrived, end)

    @property
    def missing(self) -> list[str]:
        stamps = {"arrival": self.arrived, "receipt": self.received,
                  "processing": self.process_at,
                  "composed": self.composed_at, "sent": self.sent_at}
        return [name for name, ts in stamps.items() if ts is None]

    @property
    def skew(self) -> list[str]:
        return [name for name, ms in self.segments.items()
                if ms is not None and ms < 0]

    @property
    def verdict(self) -> str:
        controllable = self.controllable_ms
        if controllable is None:
            return "unmeasurable"
        if controllable < 0:
            return "clock-skew"
        return ("31ms-class" if controllable <= self.target_ms
                else "over-target")

    @property
    def dominant_stage(self) -> str | None:
        """The controllable segment eating the budget, if measurable."""
        segs = {k: v for k, v in self.segments.items()
                if k in ("queue", "process") and v is not None and v >= 0}
        return max(segs, key=segs.get) if segs else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform, "target_ms": self.target_ms,
            "segments_ms": {k: (None if v is None else round(v, 3))
                            for k, v in self.segments.items()},
            "controllable_ms": (None if self.controllable_ms is None
                                else round(self.controllable_ms, 3)),
            "total_ms": (None if self.total_ms is None
                         else round(self.total_ms, 3)),
            "missing": self.missing, "skew": self.skew,
            "verdict": self.verdict,
            "dominant_stage": self.dominant_stage,
        }

    def render(self) -> str:
        segs = self.segments
        lines = ["🏓 pong — this message's journey:"]
        def seg_line(name: str, label: str, note: str = "") -> str:
            ms = segs[name]
            if ms is None:
                return f"· {label}: not stamped"
            if ms < 0:
                return (f"· {label}: {format_ms(ms)} — clock skew "
                        f"between stamps, not clamped")
            return f"· {label}: {format_ms(ms)}{note}"
        lines.append(seg_line("transit", "transit",
                              " (platform → Devon, not Devon's budget)"))
        lines.append(seg_line("queue", "inbound queue"))
        lines.append(seg_line("process", "processing + compose"))
        lines.append(seg_line("send_handoff", "send handoff"))
        controllable = self.controllable_ms
        if controllable is None:
            lines.append("· controllable: unmeasurable "
                         "(receipt/composed stamp missing)")
        else:
            lines.append(
                f"· controllable: {format_ms(controllable)} "
                f"vs {format_ms(self.target_ms)} target — {self.verdict}")
        if self.total_ms is not None and self.total_ms >= 0:
            lines.append(f"· end to end: {format_ms(self.total_ms)}")
        return "\n".join(lines)


def ping_breakdown(*, arrived: float | None = None,
                   meta: Mapping[str, Any] | None = None,
                   composed_at: float | None = None,
                   sent_at: float | None = None,
                   target_ms: float = PING_TARGET_MS,
                   platform: str = "") -> PingBreakdown:
    """Build a breakdown from the runtime's existing stamps.

    ``meta`` is the message meta the runtime already stamps
    (``received_at`` in ``on_message``, ``process_at`` in
    ``_process_inner``); zero/absent values mean *not stamped*.
    """
    meta = meta or {}
    def stamp(value: Any) -> float | None:
        try:
            ts = float(value or 0.0)
        except (TypeError, ValueError):
            return None
        return ts if ts > 0 else None
    return PingBreakdown(
        arrived=stamp(arrived), received=stamp(meta.get("received_at")),
        process_at=stamp(meta.get("process_at")),
        composed_at=stamp(composed_at), sent_at=stamp(sent_at),
        target_ms=target_ms, platform=platform)


# ── rolling latency + route tracker ─────────────────────────────────

class RollingLatency:
    """Bounded window of measured latencies; percentiles, not vibes."""

    def __init__(self, *, window: int = 512,
                 target_ms: float = PING_TARGET_MS) -> None:
        self._samples: deque[float] = deque(maxlen=max(8, window))
        self._errors = 0
        self._total = 0
        self._ewma: float | None = None
        self.target_ms = target_ms

    def record(self, ms: float, *, ok: bool = True) -> None:
        if ms < 0:
            raise ValueError("latency cannot be negative; "
                             "skew is reported, not recorded")
        self._samples.append(float(ms))
        self._total += 1
        if not ok:
            self._errors += 1
        self._ewma = (float(ms) if self._ewma is None
                      else 0.2 * ms + 0.8 * self._ewma)

    def percentile(self, p: float) -> float | None:
        if not self._samples:
            return None
        ordered = sorted(self._samples)
        rank = max(1, math.ceil(p / 100.0 * len(ordered)))
        return ordered[min(rank, len(ordered)) - 1]

    def summary(self) -> dict[str, Any]:
        n = len(self._samples)
        over = sum(1 for s in self._samples if s > self.target_ms)
        return {
            "samples": n, "total_recorded": self._total,
            "errors": self._errors,
            "error_rate": (round(self._errors / self._total, 4)
                           if self._total else None),
            "p50_ms": self.percentile(50), "p95_ms": self.percentile(95),
            "p99_ms": self.percentile(99),
            "max_ms": max(self._samples) if n else None,
            "ewma_ms": (None if self._ewma is None
                        else round(self._ewma, 3)),
            "target_ms": self.target_ms,
            "over_target_fraction": (round(over / n, 4) if n else None),
        }


class RouteLatencyTracker:
    """Per-route measured latency: rank routes, set hedge delays.

    The hedge delay is where the tail starts: past roughly p95 a
    route is no longer "slow", it is stuck, and a second route is
    cheaper than waiting.  With no measurements the delay is half
    the remaining budget — a stated default, replaced by evidence
    as soon as samples exist.
    """

    def __init__(self, *, window: int = 256) -> None:
        self._routes: dict[str, RollingLatency] = {}
        self._window = window

    def record(self, route: str, ms: float, *, ok: bool = True) -> None:
        self._routes.setdefault(
            route, RollingLatency(window=self._window)).record(ms, ok=ok)

    def stats(self, route: str) -> dict[str, Any]:
        rolling = self._routes.get(route)
        return (rolling.summary() if rolling
                else RollingLatency(window=self._window).summary())

    def hedge_delay_ms(self, route: str, budget: LatencyBudget) -> float:
        remaining = max(1.0, budget.remaining_ms())
        p95 = self.stats(route)["p95_ms"]
        if p95 is None:
            return remaining * 0.5
        # Hedge at the tail, but never so late the hedge itself has
        # no budget left to run in, and never instantly.
        return min(max(p95, 1.0), remaining * 0.8)

    def rank_routes(self, routes: Sequence[str]) -> list[str]:
        """Fastest healthy first; unmeasured routes keep input order
        after measured ones (unknown is not assumed fast)."""
        def key(index_route: tuple[int, str]) -> tuple[int, float, int]:
            index, route = index_route
            s = self.stats(route)
            if s["p95_ms"] is None:
                return (1, 0.0, index)
            penalty = 1.0 + 4.0 * (s["error_rate"] or 0.0)
            return (0, s["p95_ms"] * penalty, index)
        return [r for _, r in sorted(enumerate(routes), key=key)]


# ── hedged requests across routes ───────────────────────────────────

@dataclass
class AttemptRecord:
    route: str
    started_ms: float          # offset from race start
    finished_ms: float | None = None
    outcome: str = "running"   # won|failed|cancelled|expired|running
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"route": self.route,
                "started_ms": round(self.started_ms, 3),
                "finished_ms": (None if self.finished_ms is None
                                else round(self.finished_ms, 3)),
                "outcome": self.outcome, "error": self.error}


@dataclass
class HedgedResult:
    value: Any
    route: str
    elapsed_ms: float
    attempts: list[AttemptRecord]
    budget: dict[str, Any]

    @property
    def hedged(self) -> bool:
        return len(self.attempts) > 1

    def to_dict(self) -> dict[str, Any]:
        return {"route": self.route,
                "elapsed_ms": round(self.elapsed_ms, 3),
                "hedged": self.hedged,
                "attempts": [a.to_dict() for a in self.attempts],
                "budget": self.budget}


class AllRoutesFailed(Exception):
    """Every route and the fallback failed — the only dead end, and
    it arrives with the full ledger and causes, never bare."""

    def __init__(self, label: str, attempts: Sequence[AttemptRecord],
                 causes: Sequence[BaseException]) -> None:
        self.label = label
        self.attempts = list(attempts)
        self.causes = list(causes)
        detail = "; ".join(f"{a.route}: {a.error or a.outcome}"
                           for a in self.attempts)
        super().__init__(f"{label}: all routes failed ({detail})")


def _call_route(fn: Callable[..., Any], token: CancellationToken) -> Any:
    """Routes may accept the token or take no argument."""
    try:
        params = inspect.signature(fn).parameters
        takes = any(p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD,
                               p.VAR_POSITIONAL)
                    for p in params.values())
    except (TypeError, ValueError):
        takes = False
    return fn(token) if takes else fn()


def _check_hedgeable(routes: Sequence[tuple[str, Callable[..., Any]]],
                     *, idempotent: bool,
                     idempotency_key: str | None) -> None:
    if not routes:
        raise ValueError("at least one route is required")
    names = [name for name, _ in routes]
    if len(set(names)) != len(names):
        raise ValueError(f"route names must be unique: {names}")
    if len(routes) > 1 and not idempotent and not idempotency_key:
        raise ValueError(
            "hedging launches duplicate work: declare idempotent=True "
            "or pass an idempotency_key every route presents "
            "downstream; a payment/post is never hedged blind")


def hedged_call(routes: Sequence[tuple[str, Callable[..., Any]]], *,
                budget: LatencyBudget,
                hedge_after_ms: float | None = None,
                tracker: RouteLatencyTracker | None = None,
                idempotent: bool = False,
                idempotency_key: str | None = None,
                max_attempts: int | None = None) -> HedgedResult:
    """Race routes under one budget; first success wins.

    Route 1 launches immediately.  If it has not succeeded within
    the hedge delay (explicit, or the tracker's measured tail for
    that route, or half the budget), route 2 launches alongside —
    and so on.  Losers are cancelled cooperatively via their token;
    a thread that ignores the token keeps running detached and its
    late result is discarded, which the ledger says.  Budget expiry
    raises :class:`DeadlineExceeded` with the ledger attached, for
    the caller to switch strategy — see :func:`run_deadline_aware`.
    """
    _check_hedgeable(routes, idempotent=idempotent,
                     idempotency_key=idempotency_key)
    budget.check("hedge-start")
    limit = len(routes) if max_attempts is None else max(
        1, min(max_attempts, len(routes)))
    routes = list(routes)[:limit]
    if hedge_after_ms is None:
        hedge_after_ms = (tracker.hedge_delay_ms(routes[0][0], budget)
                          if tracker else budget.remaining_ms() * 0.5)
    if hedge_after_ms < 0:
        raise ValueError("hedge_after_ms cannot be negative")

    start = time.monotonic()
    def offset_ms() -> float:
        return (time.monotonic() - start) * 1000.0

    results: queue.Queue[tuple[int, bool, Any]] = queue.Queue()
    attempts: list[AttemptRecord] = []
    tokens: list[CancellationToken] = []

    def launch(index: int) -> None:
        name, fn = routes[index]
        token = CancellationToken(idempotency_key=idempotency_key)
        tokens.append(token)
        record = AttemptRecord(route=name, started_ms=offset_ms())
        attempts.append(record)

        def run() -> None:
            try:
                value = _call_route(fn, token)
            except BaseException as exc:  # noqa: BLE001 - ledgered
                record.finished_ms = offset_ms()
                record.outcome = ("cancelled" if token.cancelled
                                  else "failed")
                record.error = f"{type(exc).__name__}: {exc}"[:200]
                results.put((index, False, exc))
            else:
                record.finished_ms = offset_ms()
                record.outcome = "won"  # provisional; demoted if late
                results.put((index, True, value))

        threading.Thread(target=run, daemon=True,
                         name=f"nm-hedge-{name}").start()

    launch(0)
    launched = 1
    failures: list[BaseException] = []
    finished = 0
    while True:
        remaining = budget.remaining_ms()
        if remaining <= 0:
            for token in tokens:
                token.cancel("budget expired")
            for record in attempts:
                if record.outcome == "running":
                    record.outcome = "expired"
            raise DeadlineExceeded(
                budget.label, budget_ms=budget.total_ms,
                elapsed_ms=budget.elapsed_ms(), stage="hedged routes",
                attempts=attempts)
        wait_ms = remaining
        if launched < len(routes):
            next_hedge_at = hedge_after_ms * launched
            wait_ms = min(wait_ms, max(0.0, next_hedge_at - offset_ms()))
        try:
            index, ok, payload = results.get(timeout=wait_ms / 1000.0)
        except queue.Empty:
            if launched < len(routes) and budget.remaining_ms() > 0:
                launch(launched)
                launched += 1
                continue
            continue  # loop re-checks the budget and raises honestly
        finished += 1
        if ok:
            winner = attempts[index]
            for i, token in enumerate(tokens):
                if i != index:
                    token.cancel(f"route {winner.route} won")
                    if attempts[i].outcome in ("running", "won"):
                        attempts[i].outcome = "cancelled"
            if tracker is not None:
                tracker.record(winner.route,
                               (winner.finished_ms or offset_ms())
                               - winner.started_ms, ok=True)
            return HedgedResult(value=payload, route=winner.route,
                                elapsed_ms=offset_ms(),
                                attempts=attempts,
                                budget=budget.to_dict())
        failures.append(payload)
        if tracker is not None:
            rec = attempts[index]
            tracker.record(rec.route,
                           (rec.finished_ms or offset_ms())
                           - rec.started_ms, ok=False)
        # A fast failure is information: launch the next route now
        # instead of waiting out the hedge delay.
        if launched < len(routes):
            launch(launched)
            launched += 1
        elif finished >= launched:
            raise AllRoutesFailed(budget.label, attempts, failures)


async def ahedged_call(
        routes: Sequence[tuple[str, Callable[..., Any]]], *,
        budget: LatencyBudget,
        hedge_after_ms: float | None = None,
        tracker: RouteLatencyTracker | None = None,
        idempotent: bool = False,
        idempotency_key: str | None = None,
        max_attempts: int | None = None) -> HedgedResult:
    """Async twin of :func:`hedged_call`; losers are really cancelled.

    Route callables return awaitables and may accept the token.
    """
    _check_hedgeable(routes, idempotent=idempotent,
                     idempotency_key=idempotency_key)
    budget.check("hedge-start")
    limit = len(routes) if max_attempts is None else max(
        1, min(max_attempts, len(routes)))
    routes = list(routes)[:limit]
    if hedge_after_ms is None:
        hedge_after_ms = (tracker.hedge_delay_ms(routes[0][0], budget)
                          if tracker else budget.remaining_ms() * 0.5)
    loop = asyncio.get_running_loop()
    start = loop.time()
    def offset_ms() -> float:
        return (loop.time() - start) * 1000.0

    attempts: list[AttemptRecord] = []
    tasks: dict[int, asyncio.Task] = {}

    def launch(index: int) -> None:
        name, fn = routes[index]
        token = CancellationToken(idempotency_key=idempotency_key)
        record = AttemptRecord(route=name, started_ms=offset_ms())
        attempts.append(record)

        async def run() -> Any:
            try:
                value = await _call_route(fn, token)
            except asyncio.CancelledError:
                record.finished_ms = offset_ms()
                record.outcome = "cancelled"
                raise
            except BaseException as exc:  # noqa: BLE001 - ledgered
                record.finished_ms = offset_ms()
                record.outcome = "failed"
                record.error = f"{type(exc).__name__}: {exc}"[:200]
                raise
            record.finished_ms = offset_ms()
            record.outcome = "won"
            return value

        tasks[index] = asyncio.ensure_future(run())

    launch(0)
    launched = 1
    failures: list[BaseException] = []
    try:
        while True:
            remaining = budget.remaining_ms()
            if remaining <= 0:
                for record in attempts:
                    if record.outcome == "running":
                        record.outcome = "expired"
                raise DeadlineExceeded(
                    budget.label, budget_ms=budget.total_ms,
                    elapsed_ms=budget.elapsed_ms(),
                    stage="hedged routes", attempts=attempts)
            wait_ms = remaining
            if launched < len(routes):
                wait_ms = min(wait_ms, max(
                    0.0, hedge_after_ms * launched - offset_ms()))
            done, _ = await asyncio.wait(
                set(tasks.values()), timeout=wait_ms / 1000.0,
                return_when=asyncio.FIRST_COMPLETED)
            if not done:
                if launched < len(routes):
                    launch(launched)
                    launched += 1
                continue
            for index in sorted(tasks):
                task = tasks[index]
                if task not in done:
                    continue
                if task.cancelled():
                    continue
                exc = task.exception()
                if exc is None:
                    winner = attempts[index]
                    if tracker is not None:
                        tracker.record(
                            winner.route,
                            (winner.finished_ms or offset_ms())
                            - winner.started_ms, ok=True)
                    return HedgedResult(
                        value=task.result(), route=winner.route,
                        elapsed_ms=offset_ms(), attempts=attempts,
                        budget=budget.to_dict())
                failures.append(exc)
                if tracker is not None:
                    rec = attempts[index]
                    tracker.record(rec.route,
                                   (rec.finished_ms or offset_ms())
                                   - rec.started_ms, ok=False)
                del tasks[index]
            if launched < len(routes):
                launch(launched)
                launched += 1
            elif not tasks:
                raise AllRoutesFailed(budget.label, attempts, failures)
    finally:
        for task in tasks.values():
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks.values(),
                                 return_exceptions=True)


# ── no-timeout-weakness execution ───────────────────────────────────

_MISSING = object()


@dataclass
class Outcome:
    """What the user gets, and exactly how honest it is."""

    value: Any
    source: str                 # route name, or "fallback"
    elapsed_ms: float
    degraded: bool              # fallback/cache served: disclosed
    notice: str                 # user-facing honesty line, "" if clean
    attempts: list[AttemptRecord]
    budget: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"source": self.source,
                "elapsed_ms": round(self.elapsed_ms, 3),
                "degraded": self.degraded, "notice": self.notice,
                "attempts": [a.to_dict() for a in self.attempts],
                "budget": self.budget}


def run_deadline_aware(
        routes: Sequence[tuple[str, Callable[..., Any]]], *,
        budget: LatencyBudget,
        hedge_after_ms: float | None = None,
        tracker: RouteLatencyTracker | None = None,
        idempotent: bool = False,
        idempotency_key: str | None = None,
        fallback: Any = _MISSING,
        fallback_label: str = "cached answer") -> Outcome:
    """Deadline expiry switches strategy; it never ends the story.

    Routes race hedged under the budget.  If the budget expires or
    every route fails and a ``fallback`` value was supplied (a
    cached/stale answer, a partial result), it is served with
    ``degraded=True`` and a notice naming it — disclosed, never
    passed off as fresh.  With no fallback, the failure raises
    carrying the ledger.  What never happens: a bare timeout
    reaching the user as the final answer while a usable answer
    existed.
    """
    start = time.monotonic()
    try:
        result = hedged_call(
            routes, budget=budget, hedge_after_ms=hedge_after_ms,
            tracker=tracker, idempotent=idempotent,
            idempotency_key=idempotency_key)
    except (DeadlineExceeded, AllRoutesFailed) as exc:
        if fallback is _MISSING:
            raise
        attempts = list(getattr(exc, "attempts", []) or [])
        reason = ("ran past its deadline" if isinstance(
            exc, DeadlineExceeded) else "every route failed")
        return Outcome(
            value=fallback, source="fallback",
            elapsed_ms=(time.monotonic() - start) * 1000.0,
            degraded=True,
            notice=(f"serving {fallback_label} — the live request "
                    f"{reason}; this may be stale"),
            attempts=attempts, budget=budget.to_dict())
    return Outcome(value=result.value, source=result.route,
                   elapsed_ms=result.elapsed_ms, degraded=False,
                   notice="", attempts=result.attempts,
                   budget=result.budget)


# ── deadline-aware lanes ────────────────────────────────────────────

@dataclass
class LaneJob:
    job_id: str
    lane: str
    deadline_mono: float
    est_ms: float
    enqueued_mono: float
    seq: int = 0
    payload: Any = None

    def slack_ms(self, now: float) -> float:
        """Time to spare if started now; negative = already late."""
        return (self.deadline_mono - now) * 1000.0 - self.est_ms

    def to_dict(self, now: float) -> dict[str, Any]:
        return {"job_id": self.job_id, "lane": self.lane,
                "est_ms": self.est_ms,
                "waited_ms": round((now - self.enqueued_mono) * 1000, 3),
                "slack_ms": round(self.slack_ms(now), 3)}


class DeadlineLaneQueue:
    """Interactive first, earliest-deadline-first inside each lane.

    The owner-interactive lane never waits behind background work
    (the queue root-fix from the lane department, now deadline
    aware).  Inside a lane, EDF with aging: waiting steadily pulls
    a job's effective deadline earlier, so a long-deadline job is
    delayed under load, never starved forever.  Admission predicts
    misses while hedging/shedding can still help; shedding removes
    only background/idle work that cannot land in time, returns it
    for disclosure, and never touches interactive/standard jobs.
    """

    def __init__(self, *, aging_ms_per_s: float = 250.0) -> None:
        self._jobs: list[LaneJob] = []
        self._seq = 0
        self.aging_ms_per_s = aging_ms_per_s
        self.shed_total = 0

    def submit(self, job_id: str, *, lane: str, budget: LatencyBudget,
               est_ms: float, now: float | None = None,
               payload: Any = None) -> LaneJob:
        if lane not in _LANE_RANK:
            raise ValueError(f"unknown lane {lane!r}; lanes are {LANES}")
        if est_ms < 0:
            raise ValueError("est_ms cannot be negative")
        self._seq += 1
        job = LaneJob(job_id=job_id, lane=lane,
                      deadline_mono=budget.deadline_mono,
                      est_ms=float(est_ms),
                      enqueued_mono=time.monotonic() if now is None else now,
                      seq=self._seq, payload=payload)
        self._jobs.append(job)
        return job

    def __len__(self) -> int:
        return len(self._jobs)

    def _effective_deadline(self, job: LaneJob, now: float) -> float:
        waited_s = max(0.0, now - job.enqueued_mono)
        return job.deadline_mono - waited_s * self.aging_ms_per_s / 1000.0

    def _order(self, now: float) -> list[LaneJob]:
        return sorted(
            self._jobs,
            key=lambda j: (_LANE_RANK[j.lane],
                           self._effective_deadline(j, now), j.seq))

    def peek_order(self, now: float | None = None) -> list[LaneJob]:
        return self._order(time.monotonic() if now is None else now)

    def pop_next(self, now: float | None = None) -> LaneJob | None:
        ordered = self.peek_order(now)
        if not ordered:
            return None
        job = ordered[0]
        self._jobs.remove(job)
        return job

    def assess(self, now: float | None = None) -> list[dict[str, Any]]:
        """Per-job admission verdict, in dispatch order.

        ``action`` is the strategy, named before the miss happens:
        run, hedge (tight slack — start a second route), escalate
        (interactive predicted late: parallelise, never drop), or
        shed_candidate (background/idle that cannot land).
        """
        now = time.monotonic() if now is None else now
        verdicts = []
        for job in self._order(now):
            slack = job.slack_ms(now)
            if slack >= job.est_ms:
                action = "run"
            elif slack >= 0:
                action = "hedge"
            elif job.lane in ("background", "idle"):
                action = "shed_candidate"
            else:
                action = "escalate"
            verdicts.append({**job.to_dict(now), "action": action,
                             "feasible": slack >= 0})
        return verdicts

    def shed(self, now: float | None = None) -> list[LaneJob]:
        """Remove background/idle jobs that cannot land in time.

        Returns them so the caller discloses the shed (a shed job is
        requeued for later or reported — never silently vanished).
        Interactive/standard jobs are never shed, however late.
        """
        now = time.monotonic() if now is None else now
        doomed = [j for j in self._jobs
                  if j.lane in ("background", "idle")
                  and j.slack_ms(now) < 0]
        for job in doomed:
            self._jobs.remove(job)
        self.shed_total += len(doomed)
        return doomed

    def plan(self, *, workers: int,
             now: float | None = None) -> list[dict[str, Any]]:
        """Simulate dispatch over ``workers`` lanes: who lands late?

        Greedy list scheduling in dispatch order.  A predicted miss
        here is the moment to hedge, add a worker, or shed — not a
        post-mortem after the user already waited.
        """
        if workers < 1:
            raise ValueError("workers must be >= 1")
        now = time.monotonic() if now is None else now
        free_at = [now] * workers
        rows = []
        for job in self._order(now):
            worker = min(range(workers), key=lambda i: free_at[i])
            start = max(now, free_at[worker])
            finish = start + job.est_ms / 1000.0
            free_at[worker] = finish
            rows.append({
                "job_id": job.job_id, "lane": job.lane,
                "worker": worker,
                "start_in_ms": round((start - now) * 1000, 3),
                "finish_in_ms": round((finish - now) * 1000, 3),
                "deadline_in_ms": round(
                    (job.deadline_mono - now) * 1000, 3),
                "miss_ms": round(max(
                    0.0, (finish - job.deadline_mono) * 1000), 3),
            })
        return rows

    def stats(self, now: float | None = None) -> dict[str, Any]:
        now = time.monotonic() if now is None else now
        by_lane = {lane: 0 for lane in LANES}
        for job in self._jobs:
            by_lane[job.lane] += 1
        return {"queued": len(self._jobs), "by_lane": by_lane,
                "shed_total": self.shed_total,
                "predicted_misses": sum(
                    1 for v in self.assess(now) if not v["feasible"])}


# ── timeout root-fix audit ──────────────────────────────────────────

@dataclass(frozen=True)
class AuditFinding:
    path: str
    line: int
    kind: str
    severity: str               # high|medium|info
    evidence: str
    root_cause: str
    remediation: str

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "line": self.line, "kind": self.kind,
                "severity": self.severity, "evidence": self.evidence,
                "root_cause": self.root_cause,
                "remediation": self.remediation}


_REMEDIATIONS = {
    "unbounded_wait": (
        "give the call a deadline from a LatencyBudget slice and a "
        "strategy for expiry (hedge another route or disclosed "
        "fallback); an unbounded wait converts one stuck peer into "
        "a stuck Devon"),
    "explicit_unbounded": (
        "replace timeout=None with a budget-derived deadline; "
        "'wait forever' is a hang with extra steps"),
    "oversized_timeout": (
        "a multi-minute timeout hides a hang instead of fixing it: "
        "bound the call by the request budget, hedge at the measured "
        "tail, and classify why the peer is slow"),
    "swallowed_timeout": (
        "a swallowed timeout deletes the evidence and the user's "
        "answer: ledger the attempt, switch route/fallback with "
        "disclosure, and classify the stage that ate the budget"),
    "blocking_in_async": (
        "time.sleep inside async def stalls every conversation on "
        "the loop: await asyncio.sleep or move the work to a lane"),
    "unbounded_retry": (
        "retry inside a LatencyBudget with backoff+jitter and a "
        "retry budget; a deadline-free loop is a self-inflicted "
        "queue that never drains"),
}

_NETWORK_RECEIVERS = ("requests", "httpx", "session", "client",
                      "aiohttp", "urllib")
_HTTP_VERBS = ("get", "post", "put", "patch", "delete", "head",
               "request", "urlopen", "fetch")
_SUBPROCESS_CALLS = ("run", "check_output", "check_call", "call")
_WAIT_CALLS = ("result", "join", "get", "wait", "acquire")


def _call_name(node: ast.Call) -> tuple[str, str]:
    """(receiver, attribute-or-function name) for a call node."""
    func = node.func
    if isinstance(func, ast.Attribute):
        receiver = func.value
        recv = receiver.id if isinstance(receiver, ast.Name) else ""
        if isinstance(receiver, ast.Attribute):
            recv = receiver.attr
        return recv, func.attr
    if isinstance(func, ast.Name):
        return "", func.id
    return "", ""


def _timeout_kwarg(node: ast.Call) -> ast.expr | None:
    for kw in node.keywords:
        if kw.arg == "timeout":
            return kw.value
    return None


def audit_source(source: str, *, path: str = "<source>",
                 oversized_timeout_s: float = 600.0,
                 ) -> list[AuditFinding]:
    """Hunt timeout-causing shapes in one module's source.

    Static and conservative: it flags shapes, it does not claim a
    live hang.  A call whose timeout comes from a variable is
    accepted (the value is the caller's budget to prove); a missing
    or ``None`` timeout on a known blocking call is not.
    """
    findings: list[AuditFinding] = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [AuditFinding(
            path, exc.lineno or 0, "unparseable", "info",
            f"SyntaxError: {exc.msg}", "source does not parse",
            "fix the syntax so the audit can see this module")]
    lines = source.splitlines()

    def evidence(line: int) -> str:
        return lines[line - 1].strip()[:160] if 0 < line <= len(lines) else ""

    def add(node: ast.AST, kind: str, severity: str,
            root_cause: str) -> None:
        line = getattr(node, "lineno", 0)
        findings.append(AuditFinding(
            path, line, kind, severity, evidence(line), root_cause,
            _REMEDIATIONS[kind]))

    async_ranges: list[tuple[int, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef):
            async_ranges.append((node.lineno,
                                 node.end_lineno or node.lineno))

    def in_async(line: int) -> bool:
        return any(a <= line <= b for a, b in async_ranges)

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            receiver, name = _call_name(node)
            timeout = _timeout_kwarg(node)
            if isinstance(timeout, ast.Constant) and timeout.value is None:
                add(node, "explicit_unbounded", "high",
                    "timeout=None waits forever by declaration")
            elif (isinstance(timeout, ast.Constant)
                  and isinstance(timeout.value, (int, float))
                  and timeout.value > oversized_timeout_s):
                add(node, "oversized_timeout", "medium",
                    f"timeout={timeout.value:g}s lets a hang hide for "
                    f"{timeout.value / 60:.0f} minutes")
            elif timeout is None:
                if name in _HTTP_VERBS and receiver in _NETWORK_RECEIVERS:
                    # Module-level requests/httpx have no client
                    # default to inherit: high.  A session/client may
                    # carry a constructor timeout the audit cannot
                    # see: medium, verify — not assumed safe.
                    severity = ("high" if receiver in ("requests",
                                                       "httpx", "urllib")
                                else "medium")
                    add(node, "unbounded_wait", severity,
                        f"{receiver}.{name}() with no per-call "
                        f"timeout: one stuck peer stalls the caller "
                        f"unless a client-level deadline is proven")
                elif receiver == "subprocess" and name in _SUBPROCESS_CALLS:
                    add(node, "unbounded_wait", "high",
                        f"subprocess.{name}() with no timeout: a hung "
                        f"child hangs Devon with it")
                elif receiver == "socket" and name in (
                        "create_connection",):
                    add(node, "unbounded_wait", "medium",
                        "socket.create_connection() with no timeout "
                        "waits on the OS default, not the budget")
                elif name in _WAIT_CALLS:
                    # future.result()/thread.join()/queue.get() shapes;
                    # the receiver name must match the wait kind, so
                    # dict.get() / event.get() reads stay out.
                    hints = {
                        # asyncio Task.result() never blocks; only a
                        # concurrent Future.result() waits.
                        "result": ("future",),
                        "join": ("thread", "proc"),
                        "get": ("queue",),
                        "wait": ("event", "future"),
                        "acquire": ("lock", "semaphore"),
                    }[name]
                    # A positional argument is the timeout for
                    # result/join/wait/acquire.  For queue.get() a
                    # positional key means a dict named *queue*;
                    # a real Queue.get() blocks with no argument
                    # (or block=True) and no timeout.
                    positional_bound = bool(node.args) and (
                        name != "get" or isinstance(
                            node.args[0], ast.Constant)
                        and isinstance(node.args[0].value, bool)
                        and len(node.args) > 1)
                    dict_shaped_get = name == "get" and bool(node.args) \
                        and not (isinstance(node.args[0], ast.Constant)
                                 and isinstance(node.args[0].value, bool))
                    if (any(hint in receiver for hint in hints)
                            and not positional_bound
                            and not dict_shaped_get):
                        add(node, "unbounded_wait", "medium",
                            f"{receiver}.{name}() with no timeout "
                            f"blocks past any request budget")
            if (receiver == "time" and name == "sleep"
                    and in_async(node.lineno)):
                add(node, "blocking_in_async", "medium",
                    "time.sleep blocks the event loop for every "
                    "conversation sharing it")
        elif isinstance(node, ast.ExceptHandler):
            exc_names = []
            if isinstance(node.type, ast.Name):
                exc_names = [node.type.id]
            elif isinstance(node.type, ast.Tuple):
                exc_names = [e.id for e in node.type.elts
                             if isinstance(e, ast.Name)]
            if any("Timeout" in n or n == "TimeoutError_"
                   for n in exc_names):
                body = [b for b in node.body
                        if not isinstance(b, ast.Expr)]
                if all(isinstance(b, (ast.Pass, ast.Return,
                                      ast.Continue)) for b in body):
                    add(node, "swallowed_timeout", "high",
                        "timeout caught and discarded: no ledger, "
                        "no fallback, no evidence")
        elif isinstance(node, ast.While):
            if (isinstance(node.test, ast.Constant)
                    and node.test.value is True):
                body_src = ast.dump(node)
                has_sleep = "sleep" in body_src
                has_deadline = any(word in body_src for word in (
                    "deadline", "budget", "attempt", "retries",
                    "max_"))
                if has_sleep and not has_deadline:
                    add(node, "unbounded_retry", "medium",
                        "while True + sleep with no deadline or "
                        "attempt cap retries forever")
    findings.sort(key=lambda f: (f.line, f.kind))
    return findings


def audit_tree(root: str | Path, *, max_files: int = 2000,
               oversized_timeout_s: float = 600.0,
               ) -> list[AuditFinding]:
    """Audit a tree of .py files (bounded; unreadable files skipped
    with the skip counted in :func:`audit_summary` callers' hands)."""
    root = Path(root)
    findings: list[AuditFinding] = []
    files = sorted(root.rglob("*.py"))[:max_files] \
        if root.is_dir() else [root]
    for file in files:
        try:
            source = file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        findings.extend(audit_source(
            source, path=str(file),
            oversized_timeout_s=oversized_timeout_s))
    return findings


def audit_summary(findings: Sequence[AuditFinding]) -> dict[str, Any]:
    by_kind: dict[str, int] = {}
    by_severity: dict[str, int] = {}
    for finding in findings:
        by_kind[finding.kind] = by_kind.get(finding.kind, 0) + 1
        by_severity[finding.severity] = \
            by_severity.get(finding.severity, 0) + 1
    return {"findings": len(findings), "by_kind": by_kind,
            "by_severity": by_severity,
            "clean": not any(f.severity == "high" for f in findings)}


_STAGE_ACTIONS = {
    "queue": "the work waited, it did not run: deadline-aware lanes, "
             "interactive reserve, shed background — fix the queue, "
             "not the timeout",
    "transit": "platform transit ate the budget: another route/"
               "surface for the same conversation, hedged",
    "provider": "provider tail: hedge to a second route at the "
                "measured p95 and rank routes by evidence",
    "connect": "connect/DNS/TLS stall: pre-warm/pool connections, "
               "hedge across endpoints, check resolver health",
    "read": "slow read/stream: stream partial results, hedge, and "
            "bound the read by the remaining budget",
    "lock": "lock contention: shorten the critical section or shard "
            "per conversation; waiting on a lock is queueing in "
            "disguise",
    "cpu": "CPU saturation/GC: move CPU work off the interactive "
           "lane to a process pool; profile before adding threads",
    "compose": "compose/render is the cost: cache the card, trim "
               "the payload, render in the background lane",
    "send": "send handoff stall: queue the send with its own "
            "deadline and report delivery honestly",
}


def classify_timeout_incident(
        stage_ms: Mapping[str, float], *, budget_ms: float,
        error: str = "") -> dict[str, Any]:
    """Root-cause one timeout from its stage evidence.

    The dominant stage names the fix.  With no stage evidence the
    verdict is *unmeasurable* and the action is instrumentation —
    never a guess dressed as a diagnosis, and never a bigger
    timeout as the remedy.
    """
    stages = {k: float(v) for k, v in stage_ms.items() if v is not None}
    total = sum(stages.values())
    if not stages or total <= 0:
        return {"root_cause": "unmeasurable", "dominant_stage": None,
                "share": None, "budget_ms": budget_ms,
                "total_ms": round(total, 3),
                "actions": ["instrument stage stamps (arrival/"
                            "receipt/process/compose/sent) so the "
                            "next timeout arrives with evidence"],
                "error": error}
    dominant = max(stages, key=stages.get)
    share = stages[dominant] / total
    action = _STAGE_ACTIONS.get(
        dominant,
        f"stage {dominant!r} dominates: bound it by a budget slice, "
        f"hedge or fall back around it, and measure its tail")
    return {"root_cause": dominant, "dominant_stage": dominant,
            "share": round(share, 3), "budget_ms": budget_ms,
            "total_ms": round(total, 3),
            "over_by_ms": round(max(0.0, total - budget_ms), 3),
            "stages_ms": {k: round(v, 3) for k, v in stages.items()},
            "actions": [action,
                        "keep the deadline; expiry switches strategy "
                        "(hedge/fallback/disclosed stale), it does "
                        "not end the request"],
            "error": error}


# ── profile-aware tuning, capability invariant ──────────────────────

# kind → scheduling widths only.  The ping target and capability
# dict are NOT in this table: they do not vary, by construction.
_WIDTHS: dict[str, dict[str, int]] = {
    "termux":      {"hedge_max_attempts": 2, "interactive_workers": 1,
                    "standard_workers": 2, "background_workers": 1},
    "mobile":      {"hedge_max_attempts": 2, "interactive_workers": 1,
                    "standard_workers": 2, "background_workers": 1},
    "embedded":    {"hedge_max_attempts": 2, "interactive_workers": 1,
                    "standard_workers": 1, "background_workers": 1},
    "vps":         {"hedge_max_attempts": 3, "interactive_workers": 2,
                    "standard_workers": 4, "background_workers": 2},
    "pc":          {"hedge_max_attempts": 3, "interactive_workers": 2,
                    "standard_workers": 4, "background_workers": 2},
    "workstation": {"hedge_max_attempts": 4, "interactive_workers": 4,
                    "standard_workers": 8, "background_workers": 4},
}


def profile_latency_tuning(kind: str, *,
                           pressure: str = "normal") -> dict[str, Any]:
    """Widths for a profile; capability and the bar never move.

    Live pressure (``heavy``) shrinks background width only — the
    interactive reserve and the 31ms-class target hold on a phone
    under load exactly as on a workstation.  An unknown kind falls
    back to ``pc`` widths and says so in ``profile_note``.
    """
    requested = (kind or "").strip().lower()
    note = ""
    if requested not in _WIDTHS:
        note = f"unknown profile {requested!r}; pc widths applied"
        requested = "pc"
    widths = dict(_WIDTHS[requested])
    if pressure == "heavy":
        widths["background_workers"] = max(
            1, widths["background_workers"] // 2)
    elif pressure not in ("normal", "light"):
        raise ValueError(f"unknown pressure {pressure!r}")
    return {
        "profile": requested, "profile_note": note,
        "pressure": pressure, "widths": widths,
        "ping_target_ms": PING_TARGET_MS,
        "capability": dict(CAPABILITY_INVARIANTS),
    }


def health() -> dict[str, Any]:
    return {"department": "wave48_latency",
            "ping_target_ms": PING_TARGET_MS,
            "capability": dict(CAPABILITY_INVARIANTS),
            "profiles": list(KNOWN_PROFILES), "lanes": list(LANES),
            "layer": "core L1, stdlib only"}


def qa_self_check() -> dict[str, Any]:
    """Deterministic self-proof; no network, fake routes only."""
    checks: dict[str, bool] = {}
    base = 1_700_000_000.0
    ping = ping_breakdown(
        arrived=base, meta={"received_at": base + 0.400,
                            "process_at": base + 0.410},
        composed_at=base + 0.428, sent_at=base + 0.430)
    checks["ping_31ms_class"] = (
        ping.verdict == "31ms-class"
        and abs((ping.controllable_ms or 0) - 28.0) < 0.01)
    checks["transit_not_counted"] = (ping.segments["transit"] or 0) > 31
    missing = ping_breakdown(arrived=base)
    checks["missing_honest"] = missing.verdict == "unmeasurable"

    budget = LatencyBudget(total_ms=2000, label="self-proof")
    child = budget.child(fraction=0.25)
    checks["child_capped"] = child.total_ms <= budget.remaining_ms()

    def slow(token: CancellationToken) -> str:
        time.sleep(0.30)
        return "slow"

    def fast(token: CancellationToken) -> str:
        return "fast"

    hedged = hedged_call([("slow-route", slow), ("fast-route", fast)],
                         budget=LatencyBudget(total_ms=2000),
                         hedge_after_ms=20, idempotent=True)
    checks["hedge_wins"] = hedged.route == "fast-route" and hedged.hedged

    outcome = run_deadline_aware(
        [("stuck", slow)], budget=LatencyBudget(total_ms=30),
        fallback="cached", fallback_label="cached answer")
    checks["timeout_switches_strategy"] = (
        outcome.degraded and outcome.value == "cached"
        and "stale" in outcome.notice)

    planted = ("import requests\n"
               "requests.get('https://example.invalid')\n"
               "try:\n    pass\nexcept TimeoutError:\n    pass\n")
    kinds = {f.kind for f in audit_source(planted)}
    checks["audit_finds_unbounded"] = "unbounded_wait" in kinds
    checks["audit_finds_swallowed"] = "swallowed_timeout" in kinds

    caps = {k: profile_latency_tuning(k)["capability"]
            for k in KNOWN_PROFILES}
    checks["capability_invariant"] = len(
        {tuple(sorted(c.items())) for c in caps.values()}) == 1
    checks["ping_target_invariant"] = all(
        profile_latency_tuning(k, pressure="heavy")["ping_target_ms"]
        == PING_TARGET_MS for k in KNOWN_PROFILES)
    return {"ok": all(checks.values()), "checks": checks,
            "health": health()}


def main() -> int:
    print("wave48 latency self-proof "
          "(synthetic stamps + fake routes, no network)")
    base = 1_700_000_000.0
    print(ping_breakdown(
        arrived=base, meta={"received_at": base + 0.400,
                            "process_at": base + 0.410},
        composed_at=base + 0.428,
        sent_at=base + 0.430).render())
    result = qa_self_check()
    for name, ok in result["checks"].items():
        print(f"  {'ok ' if ok else 'FAIL'} {name}")
    print("profile widths (capability + ping target invariant):")
    for kind in KNOWN_PROFILES:
        tune = profile_latency_tuning(kind)
        print(f"  {kind:12s} {tune['widths']} "
              f"target={format_ms(tune['ping_target_ms'])}")
    print("self-proof", "OK" if result["ok"] else "FAILED")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
