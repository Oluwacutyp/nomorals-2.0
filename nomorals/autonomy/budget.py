"""Budget governor — per-organ budgets + a daily ceiling + preemption.

The existing ``nomorals.core.budgets`` tracks *error* budgets (SLO burn
rates). This module tracks *spend* budgets: tokens, money cost, and
wall-seconds, per organ, with a daily ceiling across all organs. When
an organ is over its budget — or the day is over its ceiling — work is
**deferred**, not executed, and the deferral is reported honestly
instead of silently dropped.

* :meth:`BudgetGovernor.track_spend` — record spend after work runs.
  ``time`` is accepted as an alias for ``seconds`` so callers can pass
  ``track_spend(organ, tokens=..., cost=..., time=...)``.
* :meth:`BudgetGovernor.check` — ask before work runs. Returns a dict
  with ``allowed`` (bool), ``status`` (``"allowed"`` / ``"deferred"``),
  ``reason``, and the measured spend vs. ceilings. Never raises on a
  missing organ: an unregistered organ gets the daily ceiling only.
* :meth:`BudgetGovernor.preempt` — log a preemption: low-priority work
  displaced so higher-priority work can run under the ceiling. The log
  is in-memory (``.preemptions``); pass the records on to the
  :class:`nomorals.autonomy.preemption.PreemptionLog` for a durable
  append-only copy when one is wired in.

Day boundaries use UTC dates so a restart mid-day does not reset the
spend (the governor is in-memory; a restart resets it — for durable
spend accounting, wire ``track_spend`` calls through a persisted
ledger as well. The in-memory state is the gate, not the audit trail).
"""

from __future__ import annotations

import math
import threading
import time
import uuid
from typing import Any, Callable

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = ["BudgetGovernor"]


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value if value is not None else default)
    except (TypeError, ValueError):
        return default
    # NaN/inf spend would poison every comparison (NaN >= ceiling is
    # False forever = unlimited by accident, not by owner choice).
    return out if math.isfinite(out) else default


def _spend_amount(value: Any) -> float:
    """A spend amount: finite and non-negative. Negative spend is
    not a refund channel — it would let a buggy organ buy back
    budget it already burned."""
    return max(0.0, _as_float(value))


def _ceiling(value: Any) -> float | None:
    """A ceiling: None / <= 0 / non-finite means unlimited (the
    cluster convention: 0 = no cap, owner sovereignty)."""
    if value is None:
        return None
    out = _as_float(value, 0.0)
    return out if out > 0 else None


class BudgetGovernor:
    """Per-organ spend budgets + a daily ceiling + preemption log."""

    def __init__(self, *,
                 daily_token_ceiling: float | None = None,
                 daily_cost_ceiling: float | None = None,
                 daily_seconds_ceiling: float | None = None,
                 per_organ_budgets: dict[str, dict[str, Any]] | None = None,
                 clock: Callable[[], float] | None = None,
                 context: Any = None,
                 settings: Any = None,
                 model_budget: Any = None) -> None:
        # Real ceilings from settings when not passed explicitly
        # (budget_daily_token_ceiling / _cost_ / _seconds_; 0 or
        # absent = unlimited). With a context/db, check/track_spend
        # ALSO delegate to cognition.ModelBudget — the durable
        # daily model-call ledger — so this governor and the
        # cognitive loop share one budget truth.
        self.context = context
        self._model_budget = model_budget
        cfg = settings if settings is not None else context
        if cfg is not None:
            from .knobs import knob_float
            if daily_token_ceiling is None:
                daily_token_ceiling = knob_float(
                    cfg, "budget_daily_token_ceiling", 0.0) or None
            if daily_cost_ceiling is None:
                daily_cost_ceiling = knob_float(
                    cfg, "budget_daily_cost_ceiling", 0.0) or None
            if daily_seconds_ceiling is None:
                daily_seconds_ceiling = knob_float(
                    cfg, "budget_daily_seconds_ceiling", 0.0) or None
        self.daily_token_ceiling = _ceiling(daily_token_ceiling)
        self.daily_cost_ceiling = _ceiling(daily_cost_ceiling)
        self.daily_seconds_ceiling = _ceiling(daily_seconds_ceiling)
        self._lock = threading.RLock()
        #: reservation id -> {organ, tokens, cost, seconds}
        self._reservations: dict[str, dict[str, Any]] = {}
        self.per_organ_budgets: dict[str, dict[str, float]] = {
            str(organ): {
                "tokens": _as_float(spec.get("tokens")),
                "cost": _as_float(spec.get("cost")),
                "seconds": _as_float(spec.get("seconds")),
            }
            for organ, spec in (per_organ_budgets or {}).items()
            if isinstance(spec, dict)
        }
        self._clock = clock or time.time
        self._day = self._today()
        #: organ -> {"tokens", "cost", "seconds"} spent today.
        self._spent: dict[str, dict[str, float]] = {}
        #: Preemption records, newest last. See :meth:`preempt`.
        self.preemptions: list[dict[str, Any]] = []

    # ── day rollover ─────────────────────────────────────────────

    def _today(self) -> str:
        import datetime as _dt
        return _dt.datetime.fromtimestamp(
            self._clock(), tz=_dt.timezone.utc).strftime("%Y-%m-%d")

    def _rollover(self) -> None:
        today = self._today()
        if today != self._day:
            _log.info("budget governor: day rollover %s -> %s (spend reset)",
                      self._day, today)
            self._day = today
            self._spent = {}

    def _delegate(self) -> Any:
        """The cognition ModelBudget when a context/db is available."""
        if self._model_budget is not None:
            return self._model_budget
        if self.context is not None and getattr(
                self.context, "db", None) is not None:
            try:
                from ..agents.cognition import ModelBudget
                self._model_budget = ModelBudget(self.context)
            except Exception:  # noqa: BLE001 - delegate is best-effort
                self._model_budget = None
        return self._model_budget

    # ── spend ────────────────────────────────────────────────────

    def track_spend(self, organ: str, *,
                    tokens: float = 0.0, cost: float = 0.0,
                    seconds: float = 0.0, time: float | None = None,
                    calls: float = 0.0,
                    **_ignored: Any) -> dict[str, Any]:
        """Record spend for ``organ``. ``time`` is an alias for
        ``seconds``. Returns the organ's spend snapshot after
        recording. Model calls/tokens also delegate into the durable
        cognition ModelBudget ledger when one is available."""
        with self._lock:
            return self._track_spend_locked(
                organ, tokens=tokens, cost=cost, seconds=seconds,
                time=time, calls=calls)

    def _track_spend_locked(self, organ: str, *,
                            tokens: float = 0.0, cost: float = 0.0,
                            seconds: float = 0.0,
                            time: float | None = None,
                            calls: float = 0.0) -> dict[str, Any]:
        self._rollover()
        organ = str(organ or "unknown")
        entry = self._spent.setdefault(
            organ, {"tokens": 0.0, "cost": 0.0, "seconds": 0.0})
        entry["tokens"] += _spend_amount(tokens)
        entry["cost"] += _spend_amount(cost)
        entry["seconds"] += (_spend_amount(seconds)
                             + _spend_amount(time))
        tokens = _spend_amount(tokens)
        calls = _spend_amount(calls)
        delegate = self._delegate()
        if delegate is not None and (calls or tokens):
            try:
                delegate.record(int(calls), int(tokens))
            except Exception:  # noqa: BLE001 - ledger is best-effort
                _log.debug("model budget delegate record failed",
                           exc_info=True)
        return {"organ": organ, "day": self._day, **dict(entry)}

    def spent(self, organ: str = "") -> dict[str, Any]:
        """Spend so far today: per-organ when ``organ`` is given, else
        the daily totals across all organs."""
        self._rollover()
        if organ:
            entry = self._spent.get(str(organ), {})
            out = {"organ": str(organ), "day": self._day,
                   "tokens": entry.get("tokens", 0.0),
                   "cost": entry.get("cost", 0.0),
                   "seconds": entry.get("seconds", 0.0)}
            for res in self._reservations.values():
                if res.get("organ") == str(organ):
                    for key in ("tokens", "cost", "seconds"):
                        out[key] += res.get(key, 0.0)
            return out
        totals = {"tokens": 0.0, "cost": 0.0, "seconds": 0.0}
        for entry in self._spent.values():
            for key in totals:
                totals[key] += entry.get(key, 0.0)
        for res in self._reservations.values():
            for key in totals:
                totals[key] += res.get(key, 0.0)
        return {"organ": "*", "day": self._day, **totals}

    def remaining(self, organ: str = "") -> dict[str, Any]:
        """Ceiling minus spend. ``None`` where no ceiling is set."""
        spent = self.spent(organ)
        ceilings: dict[str, float | None] = {"tokens": None, "cost": None,
                                             "seconds": None}
        if organ:
            caps = self.per_organ_budgets.get(str(organ), {})
            ceilings = {"tokens": caps.get("tokens") or None,
                        "cost": caps.get("cost") or None,
                        "seconds": caps.get("seconds") or None}
        else:
            ceilings = {"tokens": self.daily_token_ceiling,
                        "cost": self.daily_cost_ceiling,
                        "seconds": self.daily_seconds_ceiling}
        return {
            "organ": organ or "*",
            "tokens": (None if ceilings["tokens"] is None
                       else ceilings["tokens"] - spent["tokens"]),
            "cost": (None if ceilings["cost"] is None
                     else ceilings["cost"] - spent["cost"]),
            "seconds": (None if ceilings["seconds"] is None
                        else ceilings["seconds"] - spent["seconds"]),
        }

    # ── gate ─────────────────────────────────────────────────────

    def check(self, organ: str, *, priority: str = "",
              force: bool = False) -> dict[str, Any]:
        """Allowed / deferred verdict for ``organ`` before work runs.

        Owner-direct / safety work and explicit owner ``force`` are
        never deferred by a spend ceiling — the ceiling paces
        ambient autonomy, it does not outrank the owner. Reserved
        (in-flight) spend counts against ceilings so parallel
        check-then-run cannot overspend by racing.
        """
        with self._lock:
            return self._check_locked(organ, priority=priority,
                                      force=force)

    def _check_locked(self, organ: str, *, priority: str = "",
                      force: bool = False) -> dict[str, Any]:
        self._rollover()
        if force or str(priority or "").strip().lower() in (
                "safety", "owner-direct", "owner_direct", "owner",
                "urgent", "critical"):
            organ = str(organ or "unknown")
            return {
                "allowed": True, "model_budget": None,
                "status": "allowed",
                "reason": "owner-direct/force: ceiling does not "
                          "defer the owner",
                "organ": organ, "day": self._day,
                "spent": self.spent(organ), "day_spent": self.spent(),
                "remaining": self.remaining(organ),
                "owner_override": True,
            }
        organ = str(organ or "unknown")
        organ_spent = self.spent(organ)
        day_spent = self.spent()
        reasons: list[str] = []

        daily = (("tokens", self.daily_token_ceiling),
                 ("cost", self.daily_cost_ceiling),
                 ("seconds", self.daily_seconds_ceiling))
        for key, ceiling in daily:
            if ceiling is not None and day_spent[key] >= ceiling:
                reasons.append(
                    f"daily {key} ceiling reached "
                    f"({day_spent[key]:.1f}/{ceiling:.1f})")
        caps = self.per_organ_budgets.get(organ, {})
        for key in ("tokens", "cost", "seconds"):
            cap = caps.get(key) or 0.0
            if cap and organ_spent[key] >= cap:
                reasons.append(
                    f"organ {organ!r} {key} budget reached "
                    f"({organ_spent[key]:.1f}/{cap:.1f})")
        delegate = self._delegate()
        model_report = None
        if delegate is not None:
            try:
                ok, why = delegate.allow(organ)
                model_report = delegate.report()
                if not ok:
                    reasons.append(why or "model budget exhausted")
            except Exception:  # noqa: BLE001 - delegate never crashes gate
                _log.debug("model budget delegate check failed",
                           exc_info=True)
        allowed = not reasons
        return {
            "allowed": allowed,
            "model_budget": model_report,
            "status": "allowed" if allowed else "deferred",
            "reason": "; ".join(reasons) if reasons else "within budget",
            "organ": organ,
            "day": self._day,
            "spent": organ_spent,
            "day_spent": day_spent,
            "remaining": self.remaining(organ),
        }

    # ── reservations (parallel check-then-run) ───────────────────

    def reserve(self, organ: str, *, tokens: float = 0.0,
                cost: float = 0.0, seconds: float = 0.0,
                priority: str = "", force: bool = False
                ) -> dict[str, Any]:
        """Atomically check + hold budget for in-flight work.

        Parallel firings each reserving before they run cannot
        collectively overspend: reserved amounts count in
        :meth:`check`/:meth:`spent` until :meth:`commit_reservation`
        (actual spend lands) or :meth:`release_reservation`.
        Returns the check verdict plus ``reservation_id`` (None
        when deferred).
        """
        with self._lock:
            verdict = self._check_locked(organ, priority=priority,
                                         force=force)
            if not verdict["allowed"]:
                return {**verdict, "reservation_id": None}
            if not verdict.get("owner_override"):
                # The hold itself must fit: check() only proves the
                # ceiling is not already reached, so a reservation
                # larger than the remainder would overspend by
                # exactly the race reservations exist to prevent.
                wanted = {"tokens": _spend_amount(tokens),
                          "cost": _spend_amount(cost),
                          "seconds": _spend_amount(seconds)}
                day_spent = self.spent()
                organ_spent = self.spent(str(organ or "unknown"))
                caps = self.per_organ_budgets.get(
                    str(organ or "unknown"), {})
                ceilings = {
                    "tokens": self.daily_token_ceiling,
                    "cost": self.daily_cost_ceiling,
                    "seconds": self.daily_seconds_ceiling}
                for key in ("tokens", "cost", "seconds"):
                    ceiling = ceilings[key]
                    if (ceiling is not None
                            and day_spent[key] + wanted[key] > ceiling):
                        return {**verdict, "allowed": False,
                                "status": "deferred",
                                "reason": (
                                    f"daily {key} ceiling would be "
                                    f"exceeded by reservation "
                                    f"({day_spent[key]:.1f}+"
                                    f"{wanted[key]:.1f}/{ceiling:.1f})"),
                                "reservation_id": None}
                    cap = caps.get(key) or 0.0
                    if cap and organ_spent[key] + wanted[key] > cap:
                        return {**verdict, "allowed": False,
                                "status": "deferred",
                                "reason": (
                                    f"organ {organ!r} {key} budget "
                                    f"would be exceeded by "
                                    f"reservation "
                                    f"({organ_spent[key]:.1f}+"
                                    f"{wanted[key]:.1f}/{cap:.1f})"),
                                "reservation_id": None}
            rid = f"res-{uuid.uuid4().hex[:12]}"
            self._reservations[rid] = {
                "organ": str(organ or "unknown"),
                "tokens": _spend_amount(tokens),
                "cost": _spend_amount(cost),
                "seconds": _spend_amount(seconds),
            }
            return {**verdict, "reservation_id": rid}

    def commit_reservation(self, reservation_id: str, *,
                           tokens: float | None = None,
                           cost: float | None = None,
                           seconds: float | None = None,
                           calls: float = 0.0) -> bool:
        """Settle a reservation with actual spend (defaults to the
        reserved amounts). False for an unknown id."""
        with self._lock:
            res = self._reservations.pop(str(reservation_id), None)
            if res is None:
                return False
            self._track_spend_locked(
                res["organ"],
                tokens=res["tokens"] if tokens is None else tokens,
                cost=res["cost"] if cost is None else cost,
                seconds=res["seconds"] if seconds is None else seconds,
                calls=calls)
            return True

    def release_reservation(self, reservation_id: str) -> bool:
        """Drop a reservation without spending (work never ran)."""
        with self._lock:
            return self._reservations.pop(
                str(reservation_id), None) is not None

    # ── preemption ───────────────────────────────────────────────

    def preempt(self, low_priority: str, *,
                preempted_by: str = "budget-ceiling",
                reason: str = "") -> dict[str, Any]:
        """Log that ``low_priority`` work was preempted (displaced) so
        higher-priority work could run under the ceiling. Returns the
        log record. Logging is the governor's job; the caller owns the
        actual displacement (defer / cancel / pause)."""
        record = {
            "id": f"preempt-{len(self.preemptions) + 1}-{int(self._clock())}",
            "ts": self._clock(),
            "day": self._day,
            "victim": str(low_priority),
            "preempted_by": str(preempted_by),
            "reason": reason or "over budget ceiling — deferred for higher-priority work",
        }
        self.preemptions.append(record)
        _log.info("budget preemption: %s displaced by %s (%s)",
                  record["victim"], record["preempted_by"], record["reason"])
        return dict(record)

    def preemptions_for(self, organ: str = "") -> list[dict[str, Any]]:
        if not organ:
            return [dict(r) for r in self.preemptions]
        return [dict(r) for r in self.preemptions
                if r["victim"] == str(organ)
                or r["preempted_by"] == str(organ)]

    def reset(self) -> None:
        """Clear today's spend + preemption log (tests / operator reset)."""
        with self._lock:
            self._spent = {}
            self.preemptions = []
            self._reservations = {}
            self._day = self._today()
