"""Provider routing with fallback and hot-swap.

The router is what makes "which model am I talking to?" a runtime decision instead
of a config constant. It maintains an ordered chain, tracks per-provider health and
latency, fails over automatically, and can swap the active model while calls are in
flight — new calls use the new model, running ones finish on the old one.

Failover is bounded: after the chain is exhausted the caller gets a typed error
rather than an exception from whichever provider happened to be last.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import random
import statistics
import threading
import time
from collections import deque
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ..core.errors import classify
from ..core.events import EventBus
from ..core.logging_setup import get_logger
from ..core.retry import CircuitBreaker, CircuitOpen
from ..research.costs import COST_TABLE
from .base import LLMProvider, LLMResponse, Message, SamplingParams, StreamChunk
from .cassette import (CassetteStore, canonical_key, message_key,
                       recording_enabled, replay_enabled,
                       response_from_record)
from .swallow_failures import record_failure

__all__ = [
    "LLMRouter",
    "ProviderConcurrencyGate",
    "provider_gate_priority",
    "current_gate_priority",
    "normalize_gate_priority",
    "provider_width_from_tune",
    "GATE_OWNER", "GATE_OWNER_COMMAND", "GATE_STANDARD",
    "GATE_BACKGROUND",
    "ProviderHealth",
    "CostLog",
    "estimate_cost",
    "log_llm_call",
    "get_cost_log",
    "total_spend",
]

_log = get_logger(__name__)


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> None:
    """Record one llm outcome into department learning.

    Success AND failure both teach under their true label via the
    shared contract (``core.department_learning``); lazy import,
    fail-open, never blocks or breaks routing.  Detail carries
    provider/model/failure-class only — never prompt or reply text.
    """
    try:
        from ..core.department_learning import record_outcome as _shared

        _shared("llm", action, success, detail=detail,
                latency_ms=latency_ms, status=status)
    except Exception:  # noqa: BLE001 — learning never breaks work
        pass


def _record_llm_outcome(operation: str, response: Any,
                        started: float) -> None:
    """Learn from one chat/complete response under its true label.

    Auth/rate-limit/budget/consent shapes are access-path slices
    (``denied``), never model incompetence; the rest is failure.
    Cassette replays never reach here — no work, no outcome.
    """
    latency_ms = (time.monotonic() - started) * 1000.0
    provider = getattr(response, "provider", "") or ""
    model = getattr(response, "model", "") or ""
    if getattr(response, "ok", False):
        record_outcome(operation, True,
                       detail=f"provider={provider} model={model}"
                              + (" degraded" if getattr(
                                  response, "degraded", False)
                                 else ""),
                       latency_ms=latency_ms)
        return
    failure_class = str(getattr(response, "failure_class", "") or "")
    denied = failure_class in ("rate_limited", "auth", "budget",
                               "consent", "blocked")
    record_outcome(operation, False,
                   status="denied" if denied else "failure",
                   detail=f"provider={provider} model={model} "
                          f"class={failure_class or 'unknown'}: "
                          f"{getattr(response, 'error', '')}",
                   latency_ms=latency_ms)


# ── per-call cost logging (build-map #18) ────────────────────────────────────
#
# Every successful _dispatch records provider, model, tier, token usage and
# an estimated USD cost to ~/.nomorals/llm/cost.jsonl.  This is the metered
# counterpart to the research budget's planning estimates (#7): the budget
# caps a run *before* it spends; the cost log records what was *actually*
# spent, per call.  Costs are estimates, not invoices — providers change
# prices, and free tiers cost nothing.

#: Flat per-call planning estimate reused from the research budget (#7)
#: when a model has no token price below.
_FLAT_LLM_CALL_USD: float = float(COST_TABLE.get("llm_call", 0.0008))

#: USD per 1M tokens (prompt, completion) — rough public pricing for the
#: providers Devon actually uses.  Matched by provider-name substring,
#: then model-name substring.  Local/free providers are (0.0, 0.0).
_TOKEN_PRICES: dict[str, tuple[float, float]] = {
    "groq": (0.35, 0.40),
    "hf_serverless": (0.50, 0.50),
    "openrouter": (1.50, 3.00),
    "openai_compat": (2.50, 10.00),
    # Previously missing -> flat $0.0008/call regardless of tokens.
    "anthropic": (3.00, 15.00),
    "claude": (3.00, 15.00),
    "deepseek": (0.27, 1.10),
    "gemini": (0.30, 2.50),
    "ollama": (0.0, 0.0),
    # Venice cheapest text rate (Inkling 2 Mini, $0.12/$0.5 per 1M,
    # Venice docs 2026-11-24) — per-model pricing varies.
    "venice": (0.12, 0.50),
    "llama_cpp": (0.0, 0.0),
    "mock": (0.0, 0.0),
    "ocr": (0.0, 0.0),
}


def _default_cost_path() -> Path:
    return Path.home() / ".nomorals" / "llm" / "cost.jsonl"


def estimate_cost(
    provider_name: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    *,
    cached_tokens: int = 0,
    reasoning_tokens: int = 0,
) -> float:
    """Estimated USD for one LLM call.  Never raises.

    Token-priced when the provider/model is in the table, otherwise the
    flat research planning estimate (an overestimate for free tiers —
    deliberately conservative).  Cached input tokens are priced at 0.1x
    (the Anthropic/OpenAI convention); reasoning tokens ride the output
    price — they are billed even though the user never reads them, which
    is exactly why they must be counted.
    """
    try:
        model_l = (model or "").lower()
        provider_l = (provider_name or "").lower()
        # Free routes cost nothing, whatever the provider table says.
        if (model_l == "openrouter/free" or model_l.endswith(":free")
                or provider_l in ("ollama", "mock", "llama_cpp", "ocr")):
            return 0.0
        # Operator price override: NM_LLM_PRICE_<PROVIDER>="in,out" per 1M.
        override = os.environ.get(
            "NM_LLM_PRICE_" + provider_l.upper().replace("-", "_"), "")
        if override:
            try:
                pin, pout = override.split(",", 1)
                price = (float(pin), float(pout))
                fresh = max(0, prompt_tokens - max(0, cached_tokens))
                return round(
                    fresh / 1_000_000 * price[0]
                    + max(0, cached_tokens) / 1_000_000 * price[0] * 0.1
                    + max(0, completion_tokens + reasoning_tokens)
                    / 1_000_000 * price[1], 9)
            except ValueError:
                pass
        price: tuple[float, float] | None = None
        for needle in ((provider_name or "").lower(), (model or "").lower()):
            if not needle:
                continue
            for name, p in _TOKEN_PRICES.items():
                if name in needle:
                    price = p
                    break
            if price is not None:
                break
        if price is None:
            return _FLAT_LLM_CALL_USD
        per_m_prompt, per_m_completion = price
        fresh_prompt = max(0, prompt_tokens - max(0, cached_tokens))
        return round(
            (fresh_prompt / 1_000_000) * per_m_prompt
            + (max(0, cached_tokens) / 1_000_000) * per_m_prompt * 0.1
            + (max(0, completion_tokens + reasoning_tokens) / 1_000_000)
            * per_m_completion,
            9,
        )
    except Exception as exc:  # noqa: BLE001 — cost math never breaks the caller
        record_failure("router.estimate_cost", exc)
        return _FLAT_LLM_CALL_USD


class CostLog:
    """Append-only JSONL log of metered LLM spend.  Thread-safe."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else _default_cost_path()
        self._lock = threading.Lock()

    def record(
        self,
        *,
        provider: str,
        model: str = "",
        tier: str = "",
        operation: str = "chat",
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        cost_usd: float = 0.0,
        latency_ms: float = 0.0,
        cached_tokens: int = 0,
        reasoning_tokens: int = 0,
        feature: str = "",
        request_id: str = "",
    ) -> dict[str, Any]:
        """Append one call record.  Never raises; returns the entry."""
        entry: dict[str, Any] = {
            "ts": time.time(),
            "provider": provider,
            "model": model,
            "tier": tier,
            "operation": operation,
            "prompt_tokens": int(prompt_tokens),
            "completion_tokens": int(completion_tokens),
            "cost_usd": round(float(cost_usd), 9),
            "latency_ms": round(float(latency_ms), 2),
            "cached_tokens": int(cached_tokens),
            "reasoning_tokens": int(reasoning_tokens),
            "feature": feature or "",
            "request_id": request_id or "",
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self._lock:
                with open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry) + "\n")
        except Exception:  # noqa: BLE001 — logging never breaks routing
            _log.debug("cost log write failed", exc_info=True)
        return entry

    def entries(self, since: float = 0.0) -> list[dict[str, Any]]:
        """Read back entries with ts >= since.  Never raises."""
        out: list[dict[str, Any]] = []
        try:
            with open(self.path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(row, dict) and float(row.get("ts", 0.0)) >= since:
                        out.append(row)
        except FileNotFoundError as exc:
            record_failure("router.entries_missing", exc)
        except Exception:  # noqa: BLE001
            _log.debug("cost log read failed", exc_info=True)
        return out

    def total_spend(self, since: float = 0.0) -> float:
        """Sum of cost_usd for entries with ts >= since.  Never raises."""
        try:
            return round(
                sum(float(r.get("cost_usd", 0.0)) for r in self.entries(since)), 9
            )
        except Exception as exc:  # noqa: BLE001
            record_failure("router.total_spend", exc)
            return 0.0

    def breakdown(self, since: float = 0.0) -> dict[str, Any]:
        """Per-operation/per-provider aggregates (Langfuse/Helicone shape).

        Answers "which feature is burning the budget" in one call: totals
        plus per-operation and per-provider slices with calls, tokens,
        cost and average latency.  Never raises.
        """
        rows = self.entries(since)
        total = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0,
                 "cached_tokens": 0, "reasoning_tokens": 0,
                 "cost_usd": 0.0, "latency_ms": 0.0}
        by_operation: dict[str, dict[str, Any]] = {}
        by_provider: dict[str, dict[str, Any]] = {}
        for r in rows:
            for key, val in (
                ("calls", 1),
                ("prompt_tokens", r.get("prompt_tokens", 0)),
                ("completion_tokens", r.get("completion_tokens", 0)),
                ("cached_tokens", r.get("cached_tokens", 0)),
                ("reasoning_tokens", r.get("reasoning_tokens", 0)),
                ("cost_usd", r.get("cost_usd", 0.0)),
                ("latency_ms", r.get("latency_ms", 0.0)),
            ):
                try:
                    total[key] += float(val)
                except (TypeError, ValueError) as exc:
                    record_failure("router.breakdown_total_cast", exc)
            for bucket, name in (
                (by_operation, str(r.get("operation") or "chat")),
                (by_provider, str(r.get("provider") or "unknown")),
            ):
                slot = bucket.setdefault(name, {"calls": 0, "prompt_tokens": 0,
                                                "completion_tokens": 0,
                                                "cost_usd": 0.0,
                                                "latency_ms": 0.0})
                slot["calls"] += 1
                for key in ("prompt_tokens", "completion_tokens", "cost_usd",
                            "latency_ms"):
                    try:
                        slot[key] += float(r.get(key, 0.0))
                    except (TypeError, ValueError) as exc:
                        record_failure("router.breakdown_slot_cast", exc)
        for bucket in (by_operation, by_provider):
            for slot in bucket.values():
                calls = slot["calls"] or 1
                slot["avg_latency_ms"] = round(slot.pop("latency_ms") / calls, 1)
                slot["cost_usd"] = round(slot["cost_usd"], 9)
        total["calls"] = len(rows)
        total["cost_usd"] = round(total["cost_usd"], 9)
        total["avg_latency_ms"] = round(
            total.pop("latency_ms") / (len(rows) or 1), 1)
        return {"total": total, "by_operation": by_operation,
                "by_provider": by_provider}

    def budget_report(self, daily_budget: float,
                      since: float = 0.0) -> dict[str, Any]:
        """Spend vs budget with alert levels (50/80/100%).

        Never raises.  ``alert`` is "ok" | "watch" | "warning" | "exceeded".
        """
        try:
            spent = self.total_spend(since)
            budget = max(0.0, float(daily_budget))
        except Exception as exc:  # noqa: BLE001
            record_failure("router.budget_report", exc)
            return {"spent_usd": 0.0, "budget_usd": 0.0, "alert": "ok",
                    "pct": 0.0}
        if budget <= 0:
            return {"spent_usd": spent, "budget_usd": 0.0, "alert": "ok",
                    "pct": 0.0, "unlimited": True}
        pct = spent / budget * 100.0
        alert = "ok"
        if pct >= 100:
            alert = "exceeded"
        elif pct >= 80:
            alert = "warning"
        elif pct >= 50:
            alert = "watch"
        return {
            "spent_usd": spent,
            "budget_usd": budget,
            "remaining_usd": round(max(0.0, budget - spent), 9),
            "pct": round(pct, 1),
            "alert": alert,
        }


_cost_log: CostLog | None = None
_cost_log_lock = threading.Lock()


def _shared_log(path: str | Path | None = None) -> CostLog:
    global _cost_log
    if path is not None:
        return CostLog(path)
    with _cost_log_lock:
        if _cost_log is None:
            _cost_log = CostLog()
        return _cost_log


def log_llm_call(
    provider_name: str,
    model: str,
    response: Any,
    *,
    tier: str = "",
    operation: str = "chat",
    path: str | Path | None = None,
) -> float:
    """Record one successful LLM call in the cost log.

    Returns the estimated USD.  Never raises — safe to call on the hot path.
    Set ``NM_COST_LOG=off`` to skip recording (handy for test harnesses);
    the estimate is still returned.
    """
    import os as _os

    usage = getattr(response, "usage", None)
    prompt_t = int(getattr(usage, "prompt_tokens", 0) or 0)
    completion_t = int(getattr(usage, "completion_tokens", 0) or 0)
    cached_t = int(getattr(usage, "cached_tokens", 0) or 0)
    reasoning_t = int(getattr(usage, "reasoning_tokens", 0) or 0)
    feature = str(getattr(response, "feature", "") or "")
    request_id = str(getattr(response, "request_id", "") or "")
    if path is None and _os.environ.get("NM_COST_LOG", "").strip().lower() in (
        "off", "0", "no",
    ):
        # Opt-out of the default home-dir log (test harnesses); an explicit
        # path always records.  The estimate is still returned.
        return estimate_cost(provider_name, model, prompt_t, completion_t,
                             cached_tokens=cached_t,
                             reasoning_tokens=reasoning_t)
    try:
        cost = estimate_cost(provider_name, model, prompt_t, completion_t,
                             cached_tokens=cached_t,
                             reasoning_tokens=reasoning_t)
        try:
            response.cost_usd = cost
        except Exception:  # noqa: BLE001 — duck-typed responses
            pass
        _shared_log(path).record(
            provider=provider_name,
            model=model or "",
            tier=tier or "",
            operation=operation,
            prompt_tokens=prompt_t,
            completion_tokens=completion_t,
            cost_usd=cost,
            latency_ms=float(getattr(response, "latency_ms", 0.0) or 0.0),
            cached_tokens=cached_t,
            reasoning_tokens=reasoning_t,
            feature=feature,
            request_id=request_id,
        )
        return cost
    except Exception:  # noqa: BLE001
        _log.debug("log_llm_call failed", exc_info=True)
        return 0.0


def get_cost_log(since: float = 0.0, path: str | Path | None = None) -> list[dict[str, Any]]:
    """Cost-log entries with ts >= since.  Never raises."""
    return _shared_log(path).entries(since)


def total_spend(since: float = 0.0, path: str | Path | None = None) -> float:
    """Total metered USD spend since ts.  Never raises."""
    return _shared_log(path).total_spend(since)


@dataclass
class ProviderHealth:
    """Rolling health for one provider.

    The skip/retry decision is driven by :attr:`breaker` — the shared
    three-state :class:`~nomorals.core.retry.CircuitBreaker` (closed →
    open → half-open probe).  ``cooldown_until`` is kept in sync as the
    dashboard-facing surface (the console reads it directly).
    """

    name: str
    calls: int = 0
    failures: int = 0
    consecutive_failures: int = 0
    last_success: float = 0.0
    last_failure: float = 0.0
    last_error: str = ""
    total_latency_ms: float = 0.0
    cooldown_until: float = 0.0
    breaker: CircuitBreaker | None = field(default=None, repr=False)
    #: Typed failure class of the most recent failure
    #: (``nomorals.llm.failures.FailureClass`` value, "" when none).
    failure_class: str = ""
    #: Rolling successful-attempt latencies (bounded).  Drives the p50/p95
    #: used by latency-SLO shedding and adaptive timeouts — the *average*
    #: hides the tail that actually hurts interactive calls.
    latencies: deque = field(default_factory=lambda: deque(maxlen=50),
                             repr=False)

    @property
    def error_rate(self) -> float:
        return self.failures / self.calls if self.calls else 0.0

    @property
    def avg_latency_ms(self) -> float:
        return self.total_latency_ms / self.calls if self.calls else 0.0

    @property
    def p50_latency_ms(self) -> float:
        try:
            return round(statistics.median(self.latencies), 2) \
                if self.latencies else 0.0
        except statistics.StatisticsError:
            return 0.0

    @property
    def p95_latency_ms(self) -> float:
        try:
            if not self.latencies:
                return 0.0
            ordered = sorted(self.latencies)
            idx = min(len(ordered) - 1, int(len(ordered) * 0.95))
            return round(ordered[idx], 2)
        except Exception as exc:  # noqa: BLE001
            record_failure("router.p95_latency", exc)
            return 0.0

    def available(self, now: float | None = None) -> bool:
        # `now=0.0` is a valid clock reading (an injected clock at its
        # origin), not "no clock given" — `now or ...` would silently
        # substitute the real monotonic clock and report a cooling
        # provider as available.  Same guard record_failure() carries.
        return (time.monotonic() if now is None else now) >= self.cooldown_until

    def record_success(self, latency_ms: float = 0.0) -> None:
        self.calls += 1
        self.consecutive_failures = 0
        self.last_success = time.time()
        # A success is proof the provider works *now* (e.g. an in-flight
        # call that landed after a parallel failure parked it, or a key
        # rotation that healed an auth failure).  Clear the current-state
        # failure surface so routing stops skipping a proven-working
        # provider and status stops reporting it cooling / auth-failed.
        # History is not erased: calls/failures/error_rate keep it.
        self.cooldown_until = 0.0
        self.failure_class = ""
        self.last_error = ""
        if latency_ms > 0:
            self.total_latency_ms += latency_ms
            self.latencies.append(float(latency_ms))

    def record_failure(self, error: str, cooldown: float,
                       now: float | None = None) -> None:
        self.calls += 1
        self.failures += 1
        self.consecutive_failures += 1
        self.last_failure = time.time()
        self.last_error = error
        if cooldown > 0:
            # `now` lets the router pass its injected clock (tests); the
            # default keeps the old time.monotonic() behaviour.
            self.cooldown_until = (time.monotonic() if now is None else now) + cooldown

    def to_dict(self, now: float | None = None) -> dict[str, Any]:
        # `now` is the owning router's clock reading when it has one:
        # cooldown_until is stamped in that clock's units, so judging
        # "cooling_down" against a different clock can report a routable
        # provider as cooling (or the reverse).
        return {
            "name": self.name,
            "calls": self.calls,
            "failures": self.failures,
            "error_rate": round(self.error_rate, 4),
            "avg_latency_ms": round(self.avg_latency_ms, 2),
            "p50_latency_ms": self.p50_latency_ms,
            "p95_latency_ms": self.p95_latency_ms,
            "consecutive_failures": self.consecutive_failures,
            "last_error": self.last_error,
            "cooling_down": not self.available(now),
            "breaker_state": self.breaker.state if self.breaker is not None else "closed",
            "failure_class": self.failure_class,
        }


#: Consent data kind per router operation (AA-34): what would actually
#: leave the machine if this provider served the call. Vision sends the
#: image; chat/complete send the conversation. Embeddings are checked
#: separately in embed() as "embeddings_text" (capability llm.embed).
_CONSENT_DATA_KINDS = {
    "chat": "chat_history",
    "complete": "chat_history",
    "vision": "images",
}


#: Env var naming the daily LLM spend cap in USD — the general
#: mechanism for paid models (free models are exempt via ``zero_cost``
#: regardless).  Read by every live router construction site.
DAILY_BUDGET_ENV_VAR = "NM_DAILY_BUDGET_USD"


def daily_budget_from_env() -> float | None:
    """Daily LLM budget in USD from the environment, or None.

    Reads ``NM_DAILY_BUDGET_USD``.  Missing, empty, unparsable, or
    non-positive values mean "no budget configured" — the caller keeps
    the router's default (``budget_mode="required"`` blocks spendable
    chains; zero-cost chains stay exempt).  Never raises.
    """
    raw = (os.environ.get(DAILY_BUDGET_ENV_VAR, "") or "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if value > 0 else None


# ── provider concurrency gate (multi-group adoption) ────────────────────────
#
# Many public groups share one provider chain.  Without a gate, every
# group turn dispatches at once and the PROVIDER's rate limiter becomes
# the queue — 429s, cooldowns, and the owner's own call stuck behind a
# public backlog.  The gate is the queue instead, inside dispatch:
#
# * per-provider ceiling (profile-sized, owner-overridable, 0 =
#   unlimited): groups queue here, not at the provider;
# * owner reserve: non-owner work may never occupy the last
#   ``owner_reserve`` slots, so an owner-interactive call is admitted
#   immediately however deep the public backlog is;
# * priority + aging: owner < owner-command < standard < background;
#   waiting work ages toward (never past) the owner lane, so
#   background is delayed under load, never starved forever;
# * wait/peak metrics per provider, so saturation is visible.
#
# Scheduling only: the gate never shrinks context, model depth, or
# capability on any profile — it decides WHEN a call runs, not what
# the call is.  Health/breaker/budget/consent semantics are untouched:
# those checks run before the gate, and health is re-checked after
# admission (a provider that started cooling while a call queued is
# skipped, not hammered).

#: Gate priorities; lower admitted first.
GATE_OWNER = 0
GATE_OWNER_COMMAND = 5
GATE_STANDARD = 10
GATE_BACKGROUND = 20

_GATE_PRIORITY_NAMES = {
    "owner": GATE_OWNER, "interactive": GATE_OWNER,
    "owner-interactive": GATE_OWNER, "urgent": GATE_OWNER,
    "critical": GATE_OWNER, "high": GATE_OWNER_COMMAND,
    "owner-command": GATE_OWNER_COMMAND, "command": GATE_OWNER_COMMAND,
    "standard": GATE_STANDARD, "normal": GATE_STANDARD,
    "chat": GATE_STANDARD, "background": GATE_BACKGROUND,
    "low": GATE_BACKGROUND, "deferred": GATE_BACKGROUND,
    "batch": GATE_BACKGROUND,
}


def normalize_gate_priority(value: Any, *, urgency: str | None = None) -> int:
    """Any priority spelling → a gate priority int.  Explicit value
    wins; then the call's ``urgency``; default standard."""
    for candidate in (value, urgency):
        if candidate is None or candidate == "":
            continue
        if isinstance(candidate, bool):
            return GATE_OWNER if candidate else GATE_STANDARD
        if isinstance(candidate, (int, float)):
            return int(candidate)
        named = _GATE_PRIORITY_NAMES.get(str(candidate).strip().lower())
        if named is not None:
            return named
    return GATE_STANDARD


import contextvars as _contextvars

_GATE_PRIORITY_CTX: _contextvars.ContextVar = _contextvars.ContextVar(
    "nm_provider_gate_priority", default=None)


@contextlib.contextmanager
def provider_gate_priority(priority: Any) -> Any:
    """Mark this turn's provider calls with a gate priority.

    The brain/runtime wrap a turn (owner DM → ``"owner"``, owner
    command in a group → ``"owner-command"``, public group → default)
    and every router dispatch inside inherits it — including tool-loop
    and responder calls that never see a priority argument.  A
    contextvar, so concurrent turns on other threads/tasks keep their
    own priority."""
    token = _GATE_PRIORITY_CTX.set(normalize_gate_priority(priority))
    try:
        yield
    finally:
        _GATE_PRIORITY_CTX.reset(token)


def current_gate_priority() -> int | None:
    value = _GATE_PRIORITY_CTX.get()
    return None if value is None else int(value)


def _tune_field(tune: Any, *names: str) -> Any:
    """Defensive read of a RuntimeTune / sizing-envelope field.

    The envelope API is still landing, so accept every plausible
    shape: attributes on the tune, a ``sizing_envelope`` /
    ``envelope`` / ``live_signals`` attribute (object, dict, or
    callable returning either), or a plain dict tune.  Missing =
    None; the caller falls back.  Never raises."""
    if tune is None:
        return None
    sources = [tune]
    for attr in ("sizing", "sizing_envelope", "envelope",
                 "live_signals", "signals"):
        try:
            value = tune.get(attr) if isinstance(tune, dict) \
                else getattr(tune, attr, None)
            if callable(value):
                value = value()
            if value is not None:
                sources.append(value)
        except Exception:  # noqa: BLE001 — sizing never breaks routing
            continue
    for source in sources:
        for name in names:
            try:
                value = source.get(name) if isinstance(source, dict) \
                    else getattr(source, name, None)
            except Exception:  # noqa: BLE001
                value = None
            if value is not None and value != "":
                return value
    return None


def provider_width_from_tune(tune: Any) -> int | None:
    """Per-provider gate width sized from the environment envelope.

    ``max_parallel_chats`` (1-4 base) is the social width; threads and
    mission concurrency say how much parallel work the box sustains.
    Width = the widest of those signals, floored at 2 (a small box
    queues more, it never starves a group or the owner) and capped at
    32 per provider.  A live-signal scale/headroom, when the envelope
    provides one, grows or shrinks the SCHEDULING width only.
    ``model_pref`` never reduces capability — a local model is
    CPU-bound, so its width follows chats, not threads."""
    if tune is None:
        return None
    exact = _tune_field(tune, "provider_gate_width")
    try:
        if exact is not None and int(exact) > 0:
            return int(exact)  # sizing envelope is the authority
    except (TypeError, ValueError):
        pass
    def _int(*names: str) -> int:
        value = _tune_field(tune, *names)
        try:
            return int(value) if value is not None else 0
        except (TypeError, ValueError):
            return 0
    chats = _int("max_parallel_chats", "parallel_chats")
    threads = _int("threads", "thread_pool", "workers")
    missions = _int("mission_max_concurrent", "missions",
                    "mission_concurrency")
    if not (chats or threads or missions):
        return None
    model_pref = str(_tune_field(tune, "model_pref") or "")
    width = max(chats * 2, missions * 2, 2)
    if model_pref not in ("none", "small_local"):
        width = max(width, threads // 2)
    scale = _tune_field(tune, "provider_scale", "scale",
                        "headroom_scale", "headroom_factor",
                        "concurrency_scale")
    try:
        if scale is not None:
            width = int(round(width * float(scale)))
    except (TypeError, ValueError):
        pass
    pressure = str(_tune_field(tune, "pressure", "memory_pressure",
                                "load_pressure") or "").lower()
    if pressure in ("critical", "severe") and scale is None:
        width = max(2, width // 2)  # scheduling shrink, floor holds
    return max(2, min(32, width))


class _GateState:
    __slots__ = ("cond", "limit", "reserve", "inflight", "waiters",
                 "seq", "peak", "queued_peak", "calls", "wait_total_s",
                 "wait_max_s", "admitted", "holders")

    def __init__(self, limit: int, reserve: int) -> None:
        self.cond = threading.Condition()
        self.limit = limit
        self.reserve = reserve
        self.inflight = 0
        self.waiters: list[dict[str, Any]] = []
        self.seq = 0
        self.peak = 0
        self.queued_peak = 0
        self.calls = 0
        self.wait_total_s = 0.0
        self.wait_max_s = 0.0
        self.admitted: dict[str, int] = {}
        self.holders: dict[int, int] = {}  # thread ident → depth


class ProviderConcurrencyGate:
    """Per-provider admission gate with owner reserve + aging.

    ``default_limit`` 0 = unlimited (owner override).  Per-provider
    ``configure`` wins over the default.  ``slot`` yields the seconds
    spent queued.  Re-entrant on the same thread+provider (a provider
    call that itself routes must not deadlock against its own slot)."""

    def __init__(self, default_limit: int = 8, *,
                 owner_reserve: int | None = None,
                 aging_s: float = 2.0) -> None:
        self._lock = threading.Lock()
        self._states: dict[str, _GateState] = {}
        self._configured: dict[str, tuple[int, int | None]] = {}
        self.aging_s = max(0.0, float(aging_s))
        self.default_limit = int(default_limit)
        self.default_reserve = owner_reserve

    @staticmethod
    def _reserve_for(limit: int, reserve: int | None) -> int:
        if limit <= 1:
            return 0  # one slot: priority order, no reservation
        if reserve is None:
            reserve = 2 if limit >= 8 else 1
        return max(0, min(int(reserve), limit - 1))

    def set_default(self, limit: int,
                    owner_reserve: int | None = None) -> None:
        with self._lock:
            self.default_limit = int(limit)
            if owner_reserve is not None:
                self.default_reserve = owner_reserve
            for name, state in self._states.items():
                if name not in self._configured:
                    with state.cond:
                        state.limit = self.default_limit
                        state.reserve = self._reserve_for(
                            state.limit, self.default_reserve)
                        state.cond.notify_all()

    def configure(self, provider: str, limit: int,
                  owner_reserve: int | None = None) -> None:
        """Pin one provider's width (0 = unlimited).  Owner override:
        beats env, tune, and default."""
        with self._lock:
            self._configured[provider] = (int(limit), owner_reserve)
            state = self._states.get(provider)
        if state is not None:
            with state.cond:
                state.limit = int(limit)
                state.reserve = self._reserve_for(state.limit,
                                                  owner_reserve)
                state.cond.notify_all()

    def _state(self, provider: str) -> _GateState:
        with self._lock:
            state = self._states.get(provider)
            if state is None:
                limit, reserve = self._configured.get(
                    provider, (self.default_limit, self.default_reserve))
                state = _GateState(
                    int(limit), self._reserve_for(int(limit), reserve))
                self._states[provider] = state
            return state

    def _admissible(self, state: _GateState, token: dict[str, Any],
                    now: float) -> bool:
        """Would ``token`` be admitted now, fairly?  Simulate greedy
        admission over the waiter queue in effective-priority order
        (aged, then FIFO); token must be inside the simulated set.
        Non-owner waiters may only take non-reserve slots."""
        if state.limit <= 0:
            return True
        def effective(waiter: dict[str, Any]) -> float:
            prio = waiter["priority"]
            if prio <= GATE_OWNER or not self.aging_s:
                return float(prio)
            waited = max(0.0, now - waiter["since"])
            # 5 priority points per aging horizon: background (20)
            # reaches standard (10) after ~2 horizons queued, so
            # saturation delays it, never starves it.  The owner
            # lane itself is never aged past.
            return max(float(GATE_OWNER) + 0.5,
                       prio - 5.0 * waited / self.aging_s)
        ordered = sorted(state.waiters,
                         key=lambda w: (effective(w), w["seq"]))
        inflight = state.inflight
        for waiter in ordered:
            cap = state.limit if waiter["priority"] <= GATE_OWNER \
                else state.limit - state.reserve
            if inflight < cap:
                if waiter is token:
                    return True
                inflight += 1
            elif waiter is token:
                return False
        return False

    @contextlib.contextmanager
    def slot(self, provider: str, priority: Any = None, *,
             urgency: str | None = None) -> Any:
        prio = normalize_gate_priority(
            priority if priority is not None
            else current_gate_priority(), urgency=urgency)
        state = self._state(provider)
        ident = threading.get_ident()
        started = time.monotonic()
        with state.cond:
            if state.holders.get(ident):
                state.holders[ident] += 1
                state.calls += 1
                reentrant = True
            else:
                reentrant = False
                state.seq += 1
                token = {"priority": prio, "seq": state.seq,
                         "since": started}
                state.waiters.append(token)
                state.queued_peak = max(state.queued_peak,
                                        len(state.waiters))
                try:
                    while not self._admissible(
                            state, token, time.monotonic()):
                        # Timed wait so aging re-ranks even when no
                        # slot frees: a starved background waiter must
                        # eventually outrank fresh standard work.
                        state.cond.wait(timeout=0.25)
                finally:
                    if token in state.waiters:
                        state.waiters.remove(token)
                state.inflight += 1
                state.peak = max(state.peak, state.inflight)
                state.holders[ident] = 1
                state.calls += 1
                waited = time.monotonic() - started
                state.wait_total_s += waited
                state.wait_max_s = max(state.wait_max_s, waited)
                label = ("owner" if prio <= GATE_OWNER else
                         "owner_command" if prio <= GATE_OWNER_COMMAND
                         else "standard" if prio <= GATE_STANDARD
                         else "background")
                state.admitted[label] = state.admitted.get(label, 0) + 1
        try:
            yield time.monotonic() - started
        finally:
            with state.cond:
                depth = state.holders.get(ident, 1) - 1
                if depth > 0:
                    state.holders[ident] = depth
                else:
                    state.holders.pop(ident, None)
                    if not reentrant:
                        state.inflight = max(0, state.inflight - 1)
                state.cond.notify_all()

    def stats(self) -> dict[str, Any]:
        with self._lock:
            states = dict(self._states)
            configured = dict(self._configured)
        out: dict[str, Any] = {}
        for name in sorted(set(states) | set(configured)):
            state = states.get(name)
            if state is None:
                limit, reserve = configured[name]
                out[name] = {"limit": limit,
                             "owner_reserve": self._reserve_for(
                                 limit, reserve),
                             "inflight": 0, "queued": 0, "peak": 0,
                             "calls": 0}
                continue
            with state.cond:
                out[name] = {
                    "limit": state.limit,
                    "owner_reserve": state.reserve,
                    "inflight": state.inflight,
                    "queued": len(state.waiters),
                    "peak": state.peak,
                    "queued_peak": state.queued_peak,
                    "calls": state.calls,
                    "wait_total_s": round(state.wait_total_s, 3),
                    "wait_max_s": round(state.wait_max_s, 3),
                    "wait_avg_s": round(
                        state.wait_total_s / state.calls, 4)
                    if state.calls else 0.0,
                    "admitted": dict(state.admitted),
                }
        return {"default_limit": self.default_limit,
                "providers": out}


class LLMRouter:
    """Routes calls across a chain of providers.

        router = LLMRouter()
        router.add(hf_provider, primary=True)
        router.add(mock_provider)
        reply = router.chat([Message.user("hi")])
    """

    def __init__(
        self,
        *,
        cooldown_seconds: float = 30.0,
        rate_limit_cooldown_seconds: float = 120.0,
        failure_threshold: int = 3,
        max_cooldown_seconds: float = 900.0,
        auth_cooldown_seconds: float = 600.0,
        bus: EventBus | None = None,
        clock: Callable[[], float] = time.monotonic,
        repair_hooks: dict[str, Callable] | list[Callable] | None = None,
        latency_slo_ms: float = 0.0,
        half_open_probe_budget: int = 2,
        cost_log_path: str | Path | None = None,
        cassette_dir: str | Path | None = None,
        replay: bool | None = None,
        adaptive_budget: Any | None = None,
        adaptive_config: Any | None = None,
        consent_ledger: Any | None = None,
        daily_budget_usd: float | None = None,
        budget_mode: str = "required",
        model_registry: Any | None = None,
        provider_concurrency: int | None = None,
        provider_owner_reserve: int | None = None,
        tune: Any = None,
    ) -> None:
        """Create the router.

        ``cassette_dir`` / ``replay`` wire the LLM cassette store (see
        :mod:`nomorals.llm.cassette`): ``replay=True`` serves recorded
        responses instead of calling providers; None reads
        ``NM_LLM_REPLAY`` at call time. Recording is default-on
        (``NM_LLM_CASSETTE=0`` disables it). When replay is on, the
        router logs a warning at construction: a replayed cassette
        serves stale recorded answers as if live, and that must be
        visible at startup, not discovered later.

        ``daily_budget_usd`` / ``budget_mode`` (H-15 — both options,
        default safe):

        * ``budget_mode="required"`` (default): a daily budget must be
          configured (``daily_budget_usd > 0``). Until it is, any
          dispatch that could spend real money returns a typed budget
          error instead of calling a provider. Providers that declare
          ``zero_cost = True`` (the mock) are exempt — they spend
          nothing, so a missing budget cannot cause overspend through
          them, and offline tests keep working.
        * ``budget_mode="unlimited"``: explicit opt-in to uncapped
          spend. Logs a warning at construction; the caller chose it.
        Use :meth:`set_daily_budget` to configure the budget after
        construction (e.g. once settings load).

        ``model_registry`` (a :class:`nomorals.llm.registry.ModelRegistry`
        or anything with ``by_name(name).price_in_per_1m``) backs
        price-aware routing when no broker is attached: ``_route_price``
        reads registry pricing instead of returning 0.0.

        ``adaptive_budget`` attaches a
        :class:`nomorals.llm.adaptive_budget.AdaptiveBudget` for
        cost-adaptive token budgeting (downgrade tier / truncate
        context / defer non-urgent work / honest budget-exceeded
        block); ``adaptive_config`` builds one from an
        :class:`AdaptiveBudgetConfig`.  None = no adaptation — the
        router behaves exactly as before.

        ``consent_ledger`` attaches a
        :class:`nomorals.core.consent.ConsentLedger`: every provider
        attempt is then consent-checked for the data kind it would
        receive (local providers always pass; a hosted provider with
        no recorded grant is skipped and failover continues).  None =
        no consent enforcement — the router behaves exactly as before.
        """
        self._providers: list[LLMProvider] = []
        self._by_name: dict[str, LLMProvider] = {}
        self._health: dict[str, ProviderHealth] = {}
        self._active: str = ""
        self._lock = threading.RLock()
        self.cooldown_seconds = cooldown_seconds
        # Rate limits (429) get a longer cooldown — the quota window is
        # typically 60s, so hammering the provider every 30s just burns
        # more quota. Back off for 2 minutes on rate limits.
        self.rate_limit_cooldown_seconds = rate_limit_cooldown_seconds
        self.failure_threshold = failure_threshold
        # Auth/config failures (bad key, retired model name) are not
        # transient: park the provider long so we stop burning quota on a
        # credential that will never work until the operator fixes it.
        self.auth_cooldown_seconds = auth_cooldown_seconds
        # Circuit breaker: the cooldown grows exponentially with consecutive
        # failures (LiteLLM's cooldown_time pattern taken one step further —
        # a provider that fails 20 times in a row is not "transient", it is
        # down, and should not be re-probed every 30s).  Capped so a long
        # outage does not park a provider forever.
        self.max_cooldown_seconds = max_cooldown_seconds
        self.bus = bus
        self._clock = clock
        self.repair_hooks = repair_hooks if repair_hooks is not None else {}
        self.repair_cooldown_seconds = cooldown_seconds
        self._last_repair_time: dict[str, float] = {}
        # Cost-adaptive token budgeting (nomorals.llm.adaptive_budget).
        # None = no adaptation; the router behaves exactly as before.
        self.adaptive_budget = adaptive_budget
        if self.adaptive_budget is None and adaptive_config is not None:
            try:
                from .adaptive_budget import AdaptiveBudget

                self.adaptive_budget = AdaptiveBudget(adaptive_config)
            except Exception:  # noqa: BLE001 — budget never breaks routing
                _log.debug("adaptive budget construction failed",
                           exc_info=True)
                self.adaptive_budget = None
        self.stats = {"calls": 0, "failovers": 0, "failures": 0, "repairs": 0,
                      "slo_sheds": 0, "budget_blocks": 0, "key_rotations": 0,
                      "budget_adaptations": 0, "budget_defers": 0}
        # Latency SLO shedding (nexus-llm-router `latency-slo-shed`): when
        # set, a provider whose rolling p95 exceeds the SLO is skipped while
        # faster alternatives exist.  0 = disabled.
        self.latency_slo_ms = max(0.0, float(latency_slo_ms))
        # Half-open probe budget (nexus `circuit-breaker-half-open-probe`):
        # at most this many concurrent probes into recovering providers —
        # a recovering provider must not absorb the whole fleet's traffic.
        self.half_open_probe_budget = max(1, int(half_open_probe_budget))
        self._half_open_probes: dict[str, int] = {}
        # Daily spend cap (gateway-style budget).  ``daily_budget_usd``
        # is None/0 when not configured; ``budget_mode`` decides what
        # that means — ``"required"`` (default) blocks spendable
        # dispatches with a typed budget error until a budget is set
        # (see :meth:`set_daily_budget`), ``"unlimited"`` is the
        # explicit opt-in to uncapped spend.  When the metered spend
        # for the current UTC day reaches a configured cap, calls come
        # back as a typed budget error instead of spending more.
        if budget_mode not in ("required", "unlimited"):
            raise ValueError(
                f"unknown budget_mode {budget_mode!r}; choose from "
                "'required', 'unlimited'")
        self.budget_mode = budget_mode
        self.daily_budget_usd = max(0.0, float(daily_budget_usd or 0.0))
        self._budget_configured = self.daily_budget_usd > 0
        if budget_mode == "unlimited":
            _log.warning(
                "LLM router built with budget_mode='unlimited': daily "
                "spend is UNCAPPED by explicit opt-in")
        elif not self._budget_configured:
            _log.warning(
                "LLM router built with no daily budget configured "
                "(budget_mode='required'): dispatches to spendable "
                "providers will return a typed budget error until a "
                "budget is set (set_daily_budget / daily_budget_usd); "
                "zero-cost providers (mock) are exempt")
        self._budget_warned: bool = False
        self._budget_checked_at: float = 0.0
        self._budget_cached_spent: float = 0.0
        #: Last typed embedding failure (see :meth:`embed_safe`): the
        #: message :meth:`embed` hides when it returns ``[]``.
        self.last_embed_error: str = ""
        self.last_embed_failure_class: str = ""
        #: Model registry backing price-aware routing without a broker.
        self._model_registry: Any = model_registry
        #: Override for the metered cost log (tests); None → the shared
        #: ~/.nomorals/llm/cost.jsonl.
        self._cost_log_path = Path(cost_log_path) if cost_log_path else None
        # Optional capability broker (nomorals.llm.broker.ModelBroker).  When
        # unset the router keeps its original name-based behaviour exactly.
        self._broker: Any = None
        # Optional learning hook (nomorals.llm.learning.attach_learning).
        # Duck-typed on purpose: the router never imports the learning
        # module, so a broken or missing learning stack cannot break
        # routing.  While unset the dispatch path below is exactly the
        # pre-learning code.
        self._learning: Any = None
        # Optional provider-consent ledger (nomorals.core.consent.
        # ConsentLedger), enforced per provider attempt via
        # nomorals.llm.consent.provider_consent_decision (AA-34).
        # While unset the dispatch path is exactly the pre-consent
        # code — build_router attaches the file-backed ledger once the
        # owner has recorded a first grant (`nm consent grant`), so an
        # install with no grants recorded routes exactly as before.
        self._consent_ledger: Any = consent_ledger
        self._consent_skips = 0
        # LLM cassettes (record/replay). The store is lazy — no I/O
        # until the first lookup/record — so constructing it is cheap
        # even when cassettes are never used.
        self._cassette = CassetteStore(cassette_dir)
        self._replay_arg = replay
        # H-16: replay is explicit per-process and logged at startup —
        # a replayed cassette serves stale recorded answers as if
        # live, so "replay is on" must be visible in the log, not
        # discovered when an answer turns out to be months old.
        try:
            if self._replay_on():
                _log.warning(
                    "LLM cassette REPLAY is on: recorded responses will "
                    "be served instead of live providers (replay=True / "
                    "NM_LLM_REPLAY=1)")
        except Exception:  # noqa: BLE001 — telemetry never breaks construction
            pass

        # Provider concurrency gate (multi-group adoption): width
        # resolution is owner override first — explicit argument, then
        # NM_PROVIDER_CONCURRENCY (0 = unlimited), then the profile
        # tune's envelope, then 8.  ``set_tune`` may resize later only
        # when neither explicit nor env pinned it.
        self._gate_width_pinned = provider_concurrency is not None
        _env_width = (os.environ.get("NM_PROVIDER_GATE_WIDTH", "")
                      or os.environ.get(
                          "NM_PROVIDER_CONCURRENCY", "")).strip()
        if provider_concurrency is None and _env_width:
            try:
                provider_concurrency = int(_env_width)
                self._gate_width_pinned = True
            except ValueError:
                provider_concurrency = None
        if provider_owner_reserve is None:
            _env_reserve = os.environ.get(
                "NM_PROVIDER_OWNER_RESERVE", "").strip()
            if _env_reserve:
                try:
                    provider_owner_reserve = int(_env_reserve)
                except ValueError:
                    provider_owner_reserve = None
        if provider_concurrency is None:
            provider_concurrency = provider_width_from_tune(tune) or 8
        if provider_owner_reserve is None and tune is not None:
            _reserve = _tune_field(
                tune, "lane_interactive_reserve", "owner_reserve")
            try:
                if _reserve is not None:
                    provider_owner_reserve = int(_reserve)
            except (TypeError, ValueError):
                pass
        self.provider_gate = ProviderConcurrencyGate(
            int(provider_concurrency),
            owner_reserve=provider_owner_reserve)
        self._tune = tune

    def set_tune(self, tune: Any) -> LLMRouter:
        """Adopt the environment envelope for gate sizing.

        Resizes the default provider width from the tune unless the
        owner pinned it (constructor argument or env).  Scheduling
        only — never model depth or context quality."""
        self._tune = tune
        if not getattr(self, "_gate_width_pinned", False):
            width = provider_width_from_tune(tune)
            if width:
                reserve = _tune_field(
                    tune, "lane_interactive_reserve", "owner_reserve")
                try:
                    reserve = int(reserve) if reserve is not None \
                        else None
                except (TypeError, ValueError):
                    reserve = None
                self.provider_gate.set_default(width, reserve)
        return self

    def configure_provider_concurrency(
            self, provider: str, limit: int,
            owner_reserve: int | None = None) -> LLMRouter:
        """Pin one provider's gate width (0 = unlimited)."""
        self.provider_gate.configure(provider, limit,
                                     owner_reserve=owner_reserve)
        return self

    def provider_gate_stats(self) -> dict[str, Any]:
        return self.provider_gate.stats()

    def _cost_log(self) -> CostLog:
        if self._cost_log_path is not None:
            return CostLog(self._cost_log_path)
        return _shared_log()

    def set_daily_budget(self, daily_budget_usd: float) -> LLMRouter:
        """Configure (or re-configure) the daily spend cap.

        The ``budget_mode="required"`` escape hatch for routers built
        before settings load: once a budget > 0 is set, spendable
        dispatches are allowed up to the cap. Setting 0 un-configures
        the budget (dispatches block again in required mode).
        """
        self.daily_budget_usd = max(0.0, float(daily_budget_usd))
        self._budget_configured = self.daily_budget_usd > 0
        self._budget_warned = False
        self._budget_checked_at = 0.0
        self._budget_cached_spent = 0.0
        return self

    def set_model_registry(self, registry: Any | None) -> LLMRouter:
        """Attach/detach the registry backing price-aware routing
        without a broker (see :meth:`_route_price`)."""
        with self._lock:
            self._model_registry = registry
        return self

    # ── cost-adaptive token budgeting ──────────────────────────────────────
    def set_adaptive_budget(self, budget: Any | None) -> LLMRouter:
        """Attach/detach the cost-adaptive budget.  Pass ``None`` to detach."""
        with self._lock:
            self.adaptive_budget = budget
        return self

    # ── provider-consent guard (AA-34) ────────────────────────────────────
    def set_consent_ledger(self, ledger: Any | None) -> LLMRouter:
        """Attach/detach the provider-consent ledger.

        Pass ``None`` to detach (routing returns to the pre-consent
        behaviour exactly).
        """
        with self._lock:
            self._consent_ledger = ledger
        return self

    @property
    def consent_ledger(self) -> Any:
        return self._consent_ledger

    @property
    def consent_skips(self) -> int:
        """Provider attempts skipped for lack of consent, this router."""
        return self._consent_skips

    def _consent_denial(self, provider_name: str, data_kind: str, *,
                        capability: str = "llm.chat") -> str:
        """``""`` when the provider may receive ``data_kind``; otherwise
        the denial reason. No ledger attached ⇒ always ``""``.

        A consent check that itself fails DENIES: the ledger's own
        doctrine is that a corrupt/unreadable ledger must never
        silently become "everything allowed", so a broken guard fails
        closed for that provider and failover continues.
        """
        ledger = self._consent_ledger
        if ledger is None:
            return ""
        try:
            from .consent import provider_consent_decision

            decision = provider_consent_decision(
                ledger, provider_name, data_kind=data_kind,
                capability=capability)
        except Exception as exc:  # noqa: BLE001 — broken guard denies
            _log.warning("consent check failed for %s: %s",
                         provider_name, exc)
            record_failure("router.consent_check", exc)
            return f"consent check failed: {type(exc).__name__}: {exc}"
        if decision.allowed:
            return ""
        return str(decision.reason or "no consent grant recorded")

    def _adaptive_decide(self, operation: str,
                         urgency: str | None = None) -> Any | None:
        """Adaptive verdict, or None when no budget is attached / allow."""
        budget = self.adaptive_budget
        if budget is None:
            return None
        try:
            verdict = budget.decide(operation, urgency=urgency)
        except Exception:  # noqa: BLE001 — budget never breaks routing
            _log.debug("adaptive decide failed", exc_info=True)
            return None
        if verdict is None or verdict.action == "allow":
            return None
        return verdict

    def _adaptive_block_response(self, verdict: Any,
                                 operation: str) -> LLMResponse:
        """Honest block/defer response: no call is made, and the reason
        names the budget and the spend.  Never silent."""
        from .failures import FailureClass

        if verdict.deferred:
            self.stats["budget_defers"] += 1
        else:
            self.stats["budget_blocks"] += 1
        try:
            if self.bus is not None:
                self.bus.emit(
                    "llm.budget_exceeded" if verdict.blocked
                    else "llm.budget_deferred",
                    operation=operation, action=verdict.action,
                    note=verdict.note,
                    utilisation=verdict.utilisation)
        except Exception as exc:  # noqa: BLE001 — telemetry never breaks routing
            record_failure("router.adaptive_block_emit", exc)
        return LLMResponse(
            text="",
            error=verdict.note or "budget exceeded",
            failure_class=FailureClass.BUDGET.value,
            deferred=bool(verdict.deferred),
            adaptation_note=verdict.note or "",
        )

    def _adaptive_apply(self, verdict: Any, operation: str) -> None:
        """Record + announce a downgrade/truncate adaptation (no block)."""
        self.stats["budget_adaptations"] += 1
        try:
            if self.bus is not None:
                self.bus.emit("llm.budget_adapted", operation=operation,
                              action=verdict.action, note=verdict.note,
                              utilisation=verdict.utilisation)
        except Exception as exc:  # noqa: BLE001 — telemetry never breaks routing
            record_failure("router.adaptive_apply_emit", exc)

    def _adaptive_record(self, operation: str, response: LLMResponse) -> None:
        """Feed one call's actuals into the adaptive ledger.  Never raises."""
        budget = self.adaptive_budget
        if budget is None or not getattr(response, "ok", False):
            return
        try:
            usage = getattr(response, "usage", None)
            budget.record(
                operation,
                prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
                completion_tokens=int(
                    getattr(usage, "completion_tokens", 0) or 0),
                cost_usd=float(getattr(response, "cost_usd", 0.0) or 0.0),
            )
        except Exception:  # noqa: BLE001 — accounting never breaks routing
            _log.debug("adaptive record failed", exc_info=True)

    # ── registration ─────────────────────────────────────────────────────────
    def add(self, provider: LLMProvider, *, primary: bool = False, name: str = "") -> LLMRouter:
        key = name or provider.name
        with self._lock:
            if key in self._by_name:
                raise ValueError(f"provider {key!r} already registered")
            # Wrap in a lightweight shim so the same class can appear twice under
            # different names (e.g. two different HF models).
            provider.name = key
            self._by_name[key] = provider
            health = ProviderHealth(name=key)
            # One circuit breaker per provider, on the router's clock so
            # fake-clock tests and the cooldown math agree.  The breaker
            # drives the skip decision; ProviderHealth stays the stats
            # surface the console reads.
            health.breaker = CircuitBreaker(
                name=f"llm:{key}",
                failure_threshold=self.failure_threshold,
                reset_timeout=self.cooldown_seconds,
                clock=self._clock,
            )
            self._health[key] = health
            if primary or not self._active:
                self._providers.insert(0, provider)
                self._active = key
            else:
                self._providers.append(provider)
        return self

    def remove(self, name: str) -> bool:
        with self._lock:
            provider = self._by_name.pop(name, None)
            if provider is None:
                return False
            self._providers = [p for p in self._providers if p.name != name]
            self._health.pop(name, None)
            if self._active == name:
                self._active = self._providers[0].name if self._providers else ""
        return True

    def providers(self) -> list[str]:
        with self._lock:
            return [p.name for p in self._providers]

    def get(self, name: str) -> LLMProvider | None:
        with self._lock:
            return self._by_name.get(name)

    @property
    def active(self) -> str:
        with self._lock:
            return self._active

    @property
    def active_model(self) -> str:
        """Alias for ``active`` — used by the CLI."""
        return self.active

    # ── hot-swap ─────────────────────────────────────────────────────────────
    def set_active(self, name: str) -> str:
        """Switch the model used by *new* calls. In-flight calls are unaffected."""
        with self._lock:
            if name not in self._by_name:
                raise KeyError(f"unknown provider {name!r}; known: {sorted(self._by_name)}")
            previous = self._active
            self._active = name
            provider = self._by_name[name]
            self._providers = [provider] + [p for p in self._providers if p.name != name]
        if previous != name:
            _log.info("active model swapped: %s -> %s", previous or "(none)", name)
            if self.bus is not None:
                self.bus.emit("llm.swapped", previous=previous, active=name)
        return name

    def reorder(self, order: Sequence[str]) -> None:
        """Set the explicit fallback order."""
        with self._lock:
            missing = [n for n in order if n not in self._by_name]
            if missing:
                raise KeyError(f"unknown providers in order: {missing}")
            ordered = [self._by_name[n] for n in order]
            rest = [p for p in self._providers if p.name not in set(order)]
            self._providers = ordered + rest
            self._active = self._providers[0].name

    # ── capability broker ────────────────────────────────────────────────────
    def set_broker(self, broker: Any | None) -> LLMRouter:
        """Attach a :class:`nomorals.llm.broker.ModelBroker`.

        While attached, every :meth:`chat`/:meth:`complete`/:meth:`describe_image`
        first asks the broker which provider should serve the operation and
        moves the active provider there.  The broker is best-effort: if it
        has no candidate (or errors), the router falls back to its existing
        name-based chain unchanged.  Pass ``None`` to detach.
        """
        with self._lock:
            self._broker = broker
        return self

    @property
    def broker(self) -> Any | None:
        with self._lock:
            return self._broker

    # ── startup verification ───────────────────────────────────────────────
    def verify(self, *, timeout_seconds: float = 10.0) -> dict[str, Any]:
        """Probe each provider at startup to catch config errors early.

        Makes a cheap *non-generative* liveness probe against every
        registered provider — :meth:`LLMProvider.health_detail`
        (``GET /models`` for OpenAI-compatible backends; the base
        default is optimistic). The old code made a real
        ``chat("ping")`` call to every provider at startup: real money
        and latency on every boot, and a generation for a question
        nobody asked. A provider whose own ``health()`` needs a
        minimal generation (Anthropic has no cheap probe endpoint)
        still does that internally — the router no longer forces one
        on providers that have a cheaper check.

        Returns a report dict:
            {"ok": [...], "failed": [...], "details": {name: ...}}
        where each detail has "ok" (bool) and "error" (str, if failed).

        This would have prevented the "no working brain" outage: invalid
        model names (e.g. a stale Groq model, an unhosted HF model) are
        caught here, at boot, with the bad model named in the log.
        """
        report: dict[str, Any] = {"ok": [], "failed": [], "details": {}}

        for provider in list(self._providers):
            name = provider.name
            model = getattr(provider, "model", "")
            detail: dict[str, Any] = {"model": model}
            try:
                health_detail = getattr(provider, "health_detail", None)
                if callable(health_detail):
                    # verify(timeout_seconds=...) bounds the probe:
                    # providers that accept a timeout get it, older
                    # zero-arg probes keep their own budget.
                    import inspect as _inspect

                    params = _inspect.signature(
                        health_detail).parameters
                    if "timeout" in params or any(
                            p.kind is _inspect.Parameter.VAR_KEYWORD
                            for p in params.values()):
                        ok, reason = health_detail(
                            timeout=timeout_seconds)
                    else:
                        ok, reason = health_detail()
                else:
                    ok, reason = bool(provider.health()), ""
                if ok:
                    detail["ok"] = True
                    report["ok"].append(name)
                    # A passing probe is proof the provider works now —
                    # rehabilitate it.  Without this, a provider parked
                    # by an earlier config-error verify (1h cooldown)
                    # stayed skipped by every dispatch long after the
                    # operator fixed the key/model and re-verified ok:
                    # the report said "ok" while routing said "cooling
                    # down".  The probe is not a routed call, so call
                    # counters are untouched; only the parking state and
                    # current-state failure surface are cleared.
                    health = self._health.get(name)
                    if health is not None and (
                            health.cooldown_until > self._clock()
                            or health.consecutive_failures
                            or (health.breaker is not None
                                and health.breaker.state
                                != CircuitBreaker.CLOSED)):
                        health.cooldown_until = 0.0
                        health.consecutive_failures = 0
                        health.failure_class = ""
                        health.last_error = ""
                        if health.breaker is not None:
                            health.breaker.reset()
                        detail["rehabilitated"] = True
                    _log.info("llm verify: %s ok (model=%s)", name, model or "?")
                else:
                    raise RuntimeError(reason or "health probe failed")
            except Exception as exc:  # noqa: BLE001 - probe must not raise
                err = classify(exc)
                msg = err.message
                detail["ok"] = False
                detail["error"] = msg
                report["failed"].append(name)
                # 4xx = config error (bad model, bad key). Mark unhealthy
                # with a long cooldown so we don't hammer a broken config.
                # Name the model so the user knows what to fix.
                status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
                is_config_error = (
                    (isinstance(status, int) and 400 <= status < 500)
                    or "404" in msg or "not found" in msg.lower()
                    or "not hosted" in msg.lower() or "invalid" in msg.lower()
                    or "401" in msg or "403" in msg
                )
                if is_config_error:
                    self._note_failure(name, f"config error: {msg} (model={model})")
                    # Extend the cooldown: this isn't transient.
                    health = self._health.get(name)
                    if health is not None:
                        health.cooldown_until = self._clock() + 3600.0
                    _log.warning(
                        "llm verify: %s FAILED — config error (model=%r): %s. "
                        "Marked unhealthy for 1h. Fix the model name or key.",
                        name, model, msg,
                    )
                else:
                    _log.warning("llm verify: %s probe failed (transient?): %s", name, msg)
            report["details"][name] = detail

        if not report["ok"]:
            _log.error(
                "llm verify: NO working providers! Devon has no brain. "
                "Check model names and API keys. Failed: %s",
                ", ".join(report["failed"]) or "none registered",
            )
        return report

    # ── learning hook ────────────────────────────────────────────────────
    def set_learning(self, hook: Any | None) -> LLMRouter:
        """Attach/detach the learning hook.

        ``hook`` is called once per provider *attempt* as
        ``hook(operation=..., provider_name=..., success=..., latency_s=...,
        error=...)``.  It must never block the caller — the learning module
        enqueues and returns.  Any exception it raises is swallowed here:
        learning is advisory and must never break routing.  Pass ``None``
        to detach.
        """
        with self._lock:
            self._learning = hook
        return self

    @property
    def learning(self) -> Any | None:
        with self._lock:
            return self._learning

    def _note_learning(
        self,
        operation: str,
        provider_name: str,
        *,
        success: bool,
        latency_s: float,
        error: str = "",
    ) -> None:
        hook = self._learning
        if hook is None:
            return
        try:
            hook(
                operation=operation,
                provider_name=provider_name,
                success=success,
                latency_s=latency_s,
                error=error,
            )
        except Exception:  # noqa: BLE001 — learning must never break routing
            _log.debug("learning hook raised; ignoring", exc_info=True)

    def is_cooling_down(self, name: str) -> bool:
        """True when the router would currently skip ``name``.

        Used by the broker to avoid promoting a dead provider to active.
        A half-open breaker (probe admitted) does NOT count as cooling —
        the probe must be allowed through.
        """
        with self._lock:
            health = self._health.get(name)
            if health is None:
                return False
            if not health.available(self._clock()):
                return True
            breaker = health.breaker
            return breaker is not None and breaker.state == CircuitBreaker.OPEN

    def cooldown_remaining(self, name: str) -> float:
        """Seconds until ``name`` may be retried (0 when not cooling).

        The window honors BOTH skip surfaces: the health cooldown
        (``cooldown_until``) and the provider's own circuit-breaker
        reset deadline. The breaker's reset window is its own — it can
        still be open after the health cooldown lapses — and reporting
        only the cooldown would call the provider available while
        every call is still rejected at the breaker gate.
        """
        with self._lock:
            health = self._health.get(name)
            if health is None:
                return 0.0
            remaining = max(0.0, health.cooldown_until - self._clock())
            if health.breaker is not None:
                remaining = max(remaining, health.breaker.reset_remaining())
            return remaining

    def all_cooling_down(self) -> bool:
        """True when every registered provider would currently be skipped.

        False when nothing is registered (an empty chain is a config
        problem, not an outage) or when at least one provider can be
        attempted right now.  The llm ladder's health probe consults
        this: a non-empty chain of cooling providers is NOT "primary
        healed", however alive their /models endpoints look.
        """
        with self._lock:
            if not self._providers:
                return False
            return all(self.is_cooling_down(p.name)
                       for p in self._providers)

    def next_available_in(self) -> float:
        """Seconds until the earliest skipped provider can be attempted.

        0.0 when at least one provider is available now (or none are
        registered).  The llm ladder's all-down circuit breaker uses
        this as its fast-fail window: callers stop paying full ladder
        walks until a provider could actually answer.

        Each provider's remaining time is :meth:`cooldown_remaining`,
        which honors the provider's own breaker reset deadline where
        the provider exposes one. APPROXIMATION, named: a provider
        whose health carries no breaker (``breaker is None`` — not
        producible through :meth:`add`, but possible for duck-typed
        health surfaces) contributes only its health cooldown; its
        true reset is then unobservable and the window may
        under-report for that provider.
        """
        with self._lock:
            if not self._providers:
                return 0.0
            remaining: list[float] = []
            for provider in self._providers:
                if not self.is_cooling_down(provider.name):
                    return 0.0
                left = self.cooldown_remaining(provider.name)
                if left > 0:
                    remaining.append(left)
            return min(remaining) if remaining else 0.0

    # ── calling ──────────────────────────────────────────────────────────────
    def _chain(self) -> list[LLMProvider]:
        with self._lock:
            if not self._providers:
                return []
            active = self._by_name.get(self._active)
            others = [p for p in self._providers if p.name != self._active]
            return ([active] if active else []) + others

    # ── cassettes (record / replay) ──────────────────────────────────────
    def _replay_on(self) -> bool:
        """Replay on? Ctor arg wins; else the env, read at call time."""
        return self._replay_arg if self._replay_arg is not None \
            else replay_enabled()

    def _cassette_lookup(
        self, operation: str, task_kind: str, payload: Any,
        params: SamplingParams | None,
    ) -> tuple[str, LLMResponse | None]:
        """(key, replayed response | None) — None unless replay hits."""
        key = canonical_key(operation, task_kind, payload, params)
        if not self._replay_on():
            return key, None
        record = self._cassette.lookup(key)
        if record is None:
            return key, None
        return key, response_from_record(record)

    def _cassette_record(self, key: str, response: LLMResponse) -> None:
        """Record a successful live response.

        Never a replay, and never while replay is on: replay mode is
        read-only — otherwise a replay run would serve cassettes
        recorded earlier in the SAME run, and later tests would assert
        against earlier tests' recordings instead of live logic.
        """
        if self._replay_on():
            return
        if not response.ok:
            return
        if not recording_enabled():
            return
        try:
            self._cassette.record(key, response)
        except Exception:  # noqa: BLE001 — cassettes never break routing
            _log.debug("cassette record failed", exc_info=True)

    def chat(
        self, messages: Sequence[Message], params: SamplingParams | None = None,
        tier: str | None = None, task_kind: str = "",
        constraints: Any = None,
        route: dict[str, Any] | None = None,
        urgency: str | None = None, gate_priority: Any = None,
        **kw: Any
    ) -> LLMResponse:
        started = time.monotonic()
        key, replayed = self._cassette_lookup(
            "chat", task_kind, message_key(messages), params)
        if replayed is not None:
            return replayed
        verdict = self._adaptive_decide("chat", urgency)
        if verdict is not None and (verdict.blocked or verdict.deferred):
            blocked = self._adaptive_block_response(verdict, "chat")
            _record_llm_outcome("chat", blocked, started)
            return blocked
        eff_messages: Sequence[Message] = messages
        eff_params = params
        eff_route = route
        fit_note = ""
        if verdict is not None:
            self._adaptive_apply(verdict, "chat")
            if verdict.truncate:
                before = len(list(messages))
                eff_messages = verdict.apply_to_messages(
                    list(messages), task_kind=task_kind)
                dropped = before - len(eff_messages)
                if dropped > 0:
                    fit_note = f" (dropped {dropped} context turn(s))"
            if verdict.downgrade:
                eff_route = verdict.apply_to_route(route)
            if verdict.truncate:
                base = params or SamplingParams()
                eff_params = replace(
                    base, max_tokens=verdict.cap_completion(base.max_tokens))
        response = self._dispatch("chat", lambda p: p.chat(eff_messages, eff_params, **kw),
                                  require="chat",
                                  tier=tier, task_kind=task_kind,
                                  constraints=constraints, route=eff_route,
                                  urgency=urgency,
                                  gate_priority=gate_priority)
        if verdict is not None:
            response.degraded = True
            response.adaptation_note = (verdict.note + fit_note).strip()
        _record_llm_outcome("chat", response, started)
        self._cassette_record(key, response)
        return response

    def chat_stream(self, messages: Sequence[Message],
                    params: SamplingParams | None = None,
                    tier: str | None = None, task_kind: str = "",
                    route: dict[str, Any] | None = None,
                    gate_priority: Any = None, **kw: Any):
        """Streaming chat with fallback-before-first-chunk.

        Providers are tried in chain order; a provider that errors
        before emitting any delta falls over to the next. Once deltas
        have been emitted, a mid-stream error is surfaced as a final
        error chunk (never silently restarted — the caller already
        showed partial text). Budget/consent/health gates match
        _dispatch. Cost + health recorded from the final response."""
        chain = [p for p in self._chain()
                 if "chat" in p.capabilities]
        chain = self._apply_route(chain, route)
        if not chain:
            yield StreamChunk(error="no providers registered",
                              provider="", model="")
            return
        chain, blocked = self._budget_filter("chat", chain)
        if blocked is not None:
            yield StreamChunk(error=blocked.error, provider="",
                              model="", response=blocked)
            return
        allow_fallbacks = True if route is None else bool(
            route.get("allow_fallbacks", True))
        failed: list[str] = []
        for provider in chain:
            health = self._health.get(provider.name)
            if health and not health.available(self._clock()):
                failed.append(f"{provider.name} (cooling down)")
                continue
            if self._consent_ledger is not None:
                denial = self._consent_denial(provider.name, "chat_history")
                if denial:
                    self._consent_skips += 1
                    failed.append(f"{provider.name} (consent: {denial})")
                    continue
            # Provider gate parity with _dispatch: the slot is held
            # for the whole stream (a stream IS provider concurrency)
            # and released on exhaustion, error, or generator close.
            _gate_cm = self.provider_gate.slot(
                provider.name,
                gate_priority if gate_priority is not None
                else (route or {}).get("gate_priority"))
            _gate_cm.__enter__()
            if health and not health.available(self._clock()):
                failed.append(f"{provider.name} (cooling down)")
                _gate_cm.__exit__(None, None, None)
                continue
            emitted = False
            started = self._clock()
            try:
                for chunk in provider.chat_stream(messages, params, **kw):
                    if chunk.error and not emitted:
                        failed.append(f"{provider.name} ({chunk.error})")
                        self._note_failure(provider.name, chunk.error)
                        break
                    if chunk.text or chunk.tool_calls:
                        emitted = True
                    if chunk.response is not None:
                        resp = chunk.response
                        if resp.ok:
                            self._note_success(
                                provider.name,
                                (self._clock() - started) * 1000.0)
                            log_llm_call(
                                provider.name,
                                resp.model or getattr(provider, "model_id", "") or "",
                                resp, tier=tier or "", operation="chat",
                                path=self._cost_log_path)
                            if failed:
                                resp.degraded = True
                                resp.fallback_note = (
                                    "; ".join(failed)
                                    + f"; served by {provider.name}")
                        else:
                            self._note_failure(provider.name, resp.error)
                    yield chunk
                    if chunk.response is not None or chunk.error:
                        return
                else:
                    if emitted:
                        return
                    failed.append(f"{provider.name} (empty stream)")
                    continue
                # error-before-emission: fall through to next provider
                if not allow_fallbacks:
                    break
                continue
            except Exception as exc:  # noqa: BLE001
                err = classify(exc).message
                self._note_failure(provider.name, err)
                if emitted:
                    yield StreamChunk(error=err, provider=provider.name,
                                      model=getattr(provider, "model", ""))
                    return
                failed.append(f"{provider.name} ({err})")
                if not allow_fallbacks:
                    break
            finally:
                _gate_cm.__exit__(None, None, None)
        yield StreamChunk(
            error="all providers failed to stream: " + "; ".join(failed),
            provider="", model="")

    def complete(self, prompt: str, params: SamplingParams | None = None,
                 tier: str | None = None, task_kind: str = "",
                 constraints: Any = None,
                 route: dict[str, Any] | None = None,
                 urgency: str | None = None, gate_priority: Any = None,
                 **kw: Any) -> LLMResponse:
        started = time.monotonic()
        key, replayed = self._cassette_lookup(
            "complete", task_kind, {"prompt": prompt}, params)
        if replayed is not None:
            return replayed
        verdict = self._adaptive_decide("complete", urgency)
        if verdict is not None and (verdict.blocked or verdict.deferred):
            blocked = self._adaptive_block_response(verdict, "complete")
            _record_llm_outcome("complete", blocked, started)
            return blocked
        eff_prompt = prompt
        eff_params = params
        eff_route = route
        if verdict is not None:
            self._adaptive_apply(verdict, "complete")
            if verdict.truncate and verdict.context_budget_tokens is not None:
                from .context_fit import fit_prompt

                eff_prompt = fit_prompt(prompt, verdict.context_budget_tokens,
                                        task_kind)
            if verdict.downgrade:
                eff_route = verdict.apply_to_route(route)
            if verdict.truncate:
                base = params or SamplingParams()
                eff_params = replace(
                    base, max_tokens=verdict.cap_completion(base.max_tokens))
        response = self._dispatch("complete", lambda p: p.complete(eff_prompt, eff_params, **kw),
                                  require="complete",
                                  tier=tier, task_kind=task_kind,
                                  constraints=constraints, route=eff_route,
                                  urgency=urgency,
                                  gate_priority=gate_priority)
        if verdict is not None:
            response.degraded = True
            response.adaptation_note = verdict.note
        _record_llm_outcome("complete", response, started)
        self._cassette_record(key, response)
        return response

    def embed_safe(
        self, texts: Sequence[str], gate_priority: Any = None,
        **kw: Any
    ) -> tuple[list[list[float]], str]:
        """Embeddings that never raise (H-15).

        Returns ``(vectors, error)`` — the typed-error twin of
        :meth:`embed`: ``vectors`` is empty and ``error`` names the
        failure (with its failure class) when no provider could serve
        the call. ``(vectors, "")`` on success. This is the contract
        the brain already expects (``Brain.embed`` returns
        ``(vectors, error)``); the router is where it should have
        lived.
        """
        from .failures import FailureClass

        chain = [p for p in self._chain() if "embed" in p.capabilities]
        if not chain:
            error = "no registered provider supports embeddings"
            self.last_embed_error = error
            self.last_embed_failure_class = FailureClass.CONFIG.value
            return [], error
        chain, blocked = self._budget_filter("embed", chain)
        if blocked is not None:
            self.last_embed_error = blocked.error
            self.last_embed_failure_class = (
                blocked.failure_class or FailureClass.BUDGET.value)
            return [], blocked.error
        failed: list[str] = []
        skipped: list[str] = []
        last_error = ""
        for provider in chain:
            health = self._health.get(provider.name)
            if health and not health.available(self._clock()):
                skipped.append(f"{provider.name} (cooling down)")
                continue
            # Consent gate (AA-34): embeddings text is its own data
            # kind under the llm.embed capability.
            if self._consent_ledger is not None:
                denial = self._consent_denial(
                    provider.name, "embeddings_text",
                    capability="llm.embed")
                if denial:
                    self._consent_skips += 1
                    skipped.append(f"{provider.name} (consent: {denial})")
                    continue
            if health and health.breaker is not None:
                try:
                    health.breaker.before_call()
                except CircuitOpen:
                    skipped.append(f"{provider.name} (circuit open)")
                    continue
            try:
                with self.provider_gate.slot(provider.name,
                                             gate_priority):
                    if health and not health.available(self._clock()):
                        skipped.append(
                            f"{provider.name} (cooling down)")
                        continue
                    vectors = provider.embed(texts, **kw)
            except Exception as exc:  # noqa: BLE001
                last_error = classify(exc).message
                self._note_failure(provider.name, last_error)
                failed.append(provider.name)
                continue
            self._note_success(provider.name)
            if failed:
                _log.warning("embedding failover: %s failed; served by %s",
                             ", ".join(failed), provider.name)
            self.last_embed_error = ""
            self.last_embed_failure_class = ""
            return vectors, ""
        if not failed and skipped:
            # Nothing was even attempted: name the capable providers
            # that were skipped and why (mirrors _dispatch's honest
            # all-cooling shape) instead of an empty "last error".
            error = (
                f"no embedding provider available: {', '.join(skipped)}; "
                f"all providers are cooling down")
            self.last_embed_error = error
            self.last_embed_failure_class = FailureClass.UNKNOWN.value
            return [], error
        error = f"all embedding providers failed; last error: {last_error}"
        self.last_embed_error = error
        self.last_embed_failure_class = FailureClass.UNKNOWN.value
        return [], error

    def embed(self, texts: Sequence[str], gate_priority: Any = None,
              **kw: Any) -> list[list[float]]:
        """Embed texts. Never raises (H-15): on failure returns ``[]``
        and records the typed error on :attr:`last_embed_error` /
        :attr:`last_embed_failure_class`. Prefer :meth:`embed_safe`
        when the caller needs the reason — that is the typed-error
        contract; this wrapper keeps the historical return shape for
        callers that only need vectors."""
        vectors, _error = self.embed_safe(
            texts, gate_priority=gate_priority, **kw)
        return vectors

    def describe_image(
        self, image: bytes, prompt: str = "", params: SamplingParams | None = None,
        tier: str | None = None, task_kind: str = "vision",
        constraints: Any = None,
        route: dict[str, Any] | None = None,
        urgency: str | None = None, gate_priority: Any = None,
        **kw: Any
    ) -> LLMResponse:
        payload = {"image_sha256": hashlib.sha256(image).hexdigest(),
                   "prompt": prompt}
        key, replayed = self._cassette_lookup(
            "vision", task_kind, payload, params)
        if replayed is not None:
            return replayed
        verdict = self._adaptive_decide("vision", urgency)
        if verdict is not None and (verdict.blocked or verdict.deferred):
            return self._adaptive_block_response(verdict, "vision")
        eff_route = route
        if verdict is not None:
            self._adaptive_apply(verdict, "vision")
            if verdict.downgrade:
                eff_route = verdict.apply_to_route(route)
        response = self._dispatch(
            "vision",
            lambda p: p.describe_image(image, prompt, params, **kw),
            # Vision reads accept a vision model OR the OCR floor
            # (tesseract).  OCR advertises "ocr", not "vision".
            require={"vision", "ocr"},
            tier=tier,
            task_kind=task_kind,
            constraints=constraints,
            route=eff_route,
            urgency=urgency,
            gate_priority=gate_priority,
        )
        if verdict is not None:
            response.degraded = True
            response.adaptation_note = verdict.note
        self._cassette_record(key, response)
        return response

    # ── routing policy (OpenRouter-style per-request knobs) ──────────────────
    def _route_price(self, provider_name: str) -> float:
        """USD/1M input tokens for a provider.

        Broker card when attached; otherwise the attached model
        registry's pricing (``ModelRegistry.set_pricing``); otherwise
        0.0 (free/unknown — price sort then falls back to name order,
        and ``max_price`` cannot exclude an unpriced provider, which
        the caller sees in the route trace).
        """
        try:
            broker = self._broker
            if broker is not None:
                for card in broker.cards():
                    if card.provider == provider_name:
                        return float(card.price_per_1m_in)
        except Exception as exc:  # noqa: BLE001
            record_failure("router.route_price", exc)
        try:
            registry = self._model_registry
            if registry is not None:
                record = None
                by_name = getattr(registry, "by_name", None)
                if callable(by_name):
                    record = by_name(provider_name)
                if record is None:
                    get = getattr(registry, "get", None)
                    if callable(get):
                        try:
                            record = get(provider_name)
                        except Exception:  # noqa: BLE001 — unknown id
                            record = None
                if record is not None:
                    price = getattr(record, "price_in_per_1m", None)
                    if callable(price):
                        return float(price())
                    if price is not None:
                        return float(price)
        except Exception as exc:  # noqa: BLE001
            record_failure("router.route_price_registry", exc)
        return 0.0

    def _apply_route(
        self,
        chain: list[LLMProvider],
        route: dict[str, Any] | None,
    ) -> list[LLMProvider]:
        """Apply per-request routing knobs (OpenRouter provider-routing style).

        ``route`` keys: ``sort`` ("latency"|"price"|"throughput"),
        ``only`` / ``ignore`` (provider names), ``max_price`` (USD/1M
        input tokens).  Then latency-SLO shedding drops slow providers
        while faster alternatives exist.
        """
        route = route or {}
        only = route.get("only")
        ignore = route.get("ignore")
        names_only = {only} if isinstance(only, str) else set(only or ())
        names_ignore = {ignore} if isinstance(ignore, str) else set(ignore or ())
        out = [p for p in chain
               if (not names_only or p.name in names_only)
               and p.name not in names_ignore]
        prefer = route.get("prefer")
        names_prefer = [prefer] if isinstance(prefer, str) else list(prefer or ())
        if names_prefer:
            rank = {name: i for i, name in enumerate(names_prefer)}
            out.sort(key=lambda p: rank.get(p.name, len(rank)))
        max_price = route.get("max_price")
        if max_price is not None:
            try:
                cap = float(max_price)
                out = [p for p in out if self._route_price(p.name) <= cap]
            except (TypeError, ValueError) as exc:
                record_failure("router.max_price_cap", exc)
        if self.latency_slo_ms > 0 and len(out) > 1:
            def _under_slo(p: LLMProvider) -> bool:
                health = self._health.get(p.name)
                if health is None:
                    return True
                p95 = health.p95_latency_ms
                return p95 <= 0.0 or p95 <= self.latency_slo_ms

            fast = [p for p in out if _under_slo(p)]
            if fast and len(fast) < len(out):
                shed = [p.name for p in out if p not in fast]
                self.stats["slo_sheds"] += len(shed)
                _log.info("slo shed (p95 > %.0fms): %s",
                          self.latency_slo_ms, ", ".join(shed))
                out = fast
        sort = str(route.get("sort") or "").lower()
        if sort in ("latency", "throughput"):
            out.sort(key=lambda p: (
                self._health[p.name].p50_latency_ms or float("inf"), p.name))
        elif sort == "price":
            out.sort(key=lambda p: (self._route_price(p.name), p.name))
        return out

    def _rotate_provider_key(self, provider: LLMProvider) -> bool:
        """Bifrost-style key pooling: rotate to the next API key on 429.

        A different key from the SAME provider is tried before failing over
        to another provider — the quota that is exhausted is usually the
        key's, not the provider's.  True when a rotation happened.
        """
        rotate = getattr(provider, "rotate_key", None)
        if not callable(rotate):
            return False
        try:
            if rotate():
                self.stats["key_rotations"] += 1
                _log.info("key pool rotation on %s (rate limited)",
                          provider.name)
                return True
        except Exception:  # noqa: BLE001
            _log.debug("key rotation failed on %s", provider.name,
                       exc_info=True)
        return False

    def _attempt_with_rotation(
        self,
        provider: LLMProvider,
        call: Callable[[LLMProvider], LLMResponse],
    ) -> tuple[LLMResponse, str]:
        """One provider attempt, rotating the key pool once on 429.

        Returns (response, failure_class).  ``response.ok`` is False on
        failure; the caller records it exactly once.
        """
        from .failures import FailureClass, classify_failure

        for key_try in range(2):
            try:
                response = call(provider)
            except Exception as exc:  # noqa: BLE001 - never let a provider crash the router
                error = classify(exc)
                note = f"{error.code}: {error.message}"
                info = classify_failure(note, exc)
                if (info.failure_class is FailureClass.RATE_LIMITED
                        and key_try == 0
                        and self._rotate_provider_key(provider)):
                    continue
                return (LLMResponse(
                    text="",
                    model=provider.model_id,
                    provider=provider.name,
                    error=note,
                ), info.failure_class.value)
            if response.ok:
                return response, ""
            note = response.error or "unknown error"
            info = classify_failure(note)
            if (info.failure_class is FailureClass.RATE_LIMITED
                    and key_try == 0
                    and self._rotate_provider_key(provider)):
                continue
            return response, info.failure_class.value
        return (LLMResponse(text="", model=provider.model_id,
                            provider=provider.name,
                            error="key rotation exhausted"),
                FailureClass.RATE_LIMITED.value)

    def _budget_block(
        self, operation: str, chain: list[LLMProvider] | None = None
    ) -> LLMResponse | None:
        """Typed budget error when the daily cap is reached, else None.

        Two block conditions (H-15):

        * ``budget_mode="required"`` and no budget configured: any
          dispatch that could spend real money is blocked. A chain of
          only ``zero_cost`` providers (the mock) is exempt — it spends
          nothing. ``budget_mode="unlimited"`` never blocks here.
        * a configured cap that the metered spend for the current UTC
          day has reached.

        The spend check is cached for 30s so the metered log is not read on
        every call.  Never raises — a broken budget check must not break
        routing.
        """
        from .failures import FailureClass

        if self.budget_mode == "unlimited":
            return None
        if not self._budget_configured:
            if chain and any(
                    getattr(p, "zero_cost", False) for p in chain):
                return None  # free route exists; _budget_filter trims paid
            return LLMResponse(
                text="",
                error=("no daily LLM budget configured (budget_mode="
                       "'required'): set daily_budget_usd or call "
                       "set_daily_budget(), or pass "
                       "budget_mode='unlimited' to explicitly opt in to "
                       "uncapped spend"),
                failure_class=FailureClass.BUDGET.value,
            )
        try:
            now = time.time()
            if now - self._budget_checked_at < 30.0:
                spent = self._budget_cached_spent
            else:
                day_start = now - (now % 86400)  # UTC day boundary
                spent = self._cost_log().total_spend(day_start)
                self._budget_checked_at = now
                self._budget_cached_spent = spent
            if spent >= self.daily_budget_usd:
                if chain and any(getattr(p, "zero_cost", False)
                                 for p in chain):
                    return None  # free routes keep serving past the cap
                self.stats["budget_blocks"] += 1
                return LLMResponse(
                    text="",
                    error=(f"daily LLM budget ${self.daily_budget_usd:.2f} "
                           f"reached (spent ${spent:.4f}); no further calls "
                           f"until the next UTC day"),
                    failure_class=FailureClass.BUDGET.value,
                )
            if (not self._budget_warned
                    and spent >= 0.8 * self.daily_budget_usd
                    and self.bus is not None):
                self._budget_warned = True
                try:
                    self.bus.emit("llm.budget_warning", spent_usd=spent,
                                  budget_usd=self.daily_budget_usd,
                                  operation=operation)
                except Exception as exc:  # noqa: BLE001
                    record_failure("router.budget_warning_emit", exc)
        except Exception:  # noqa: BLE001 — budget must never break routing
            _log.debug("budget check failed", exc_info=True)
        return None

    def _budget_filter(
        self, operation: str, chain: list[LLMProvider]
    ) -> tuple[list[LLMProvider], LLMResponse | None]:
        """Budget gate as a filter, not a wall.

        When spend is not allowed (no budget configured in required
        mode, or the daily cap is reached), spendable providers are
        removed and zero-cost providers keep serving. Only when no
        zero-cost provider remains is the call blocked."""
        blocked = self._budget_block(operation, chain)
        if blocked is not None:
            return [], blocked
        if self.budget_mode == "unlimited":
            return chain, None
        spend_allowed = self._budget_configured
        if spend_allowed:
            try:
                now = time.time()
                if now - self._budget_checked_at < 30.0:
                    spent = self._budget_cached_spent
                else:
                    day_start = now - (now % 86400)
                    spent = self._cost_log().total_spend(day_start)
                    self._budget_checked_at = now
                    self._budget_cached_spent = spent
                spend_allowed = spent < self.daily_budget_usd
            except Exception:  # noqa: BLE001
                spend_allowed = True
        if spend_allowed:
            return chain, None
        free = [p for p in chain if getattr(p, "zero_cost", False)]
        return free, None

    def _dispatch(
        self,
        operation: str,
        call: Callable[[LLMProvider], LLMResponse],
        *,
        require: str | Collection[str] | None = None,
        tier: str | None = None,
        task_kind: str = "",
        constraints: Any = None,
        route: dict[str, Any] | None = None,
        urgency: str | None = None,
        gate_priority: Any = None,
    ) -> LLMResponse:
        # Cost-adaptive safety net: chat()/complete()/describe_image()
        # already gated, but a direct _dispatch must still block/defer.
        # (Downgrade/truncate are applied by the callers, which own the
        # messages; _dispatch only enforces block/defer here.)
        _verdict = self._adaptive_decide(operation, urgency)
        if _verdict is not None and (_verdict.blocked or _verdict.deferred):
            return self._adaptive_block_response(_verdict, operation)
        # Broker consult (opt-in): let the capability broker pick the starting
        # provider for this operation.  The task_kind is threaded through so
        # the broker's task specialisation (code → code-tuned, vision → VLM)
        # actually fires — previously consult() dropped it and every call
        # looked like generic chat.  Best-effort — on any failure the
        # original name-based chain below is used untouched.
        if self._broker is not None:
            try:
                self._broker.consult(self, operation, task_kind, constraints)
            except Exception:  # noqa: BLE001 — broker must never break routing
                _log.debug("broker consult raised; using name-based chain",
                           exc_info=True)
        chain = self._chain()
        if require is not None and chain:
            # An empty chain falls through to the "no providers
            # registered" response below — a router with nothing
            # registered must not raise (test_empty_router_does_not_explode).
            # A single token or a set of acceptable tokens: a provider is
            # eligible when ANY required token is in its capabilities.
            # (Vision reads accept {"vision", "ocr"}; chat accepts only
            # "chat" — an OCR provider is never a chat fallback.)
            required = {require} if isinstance(require, str) else set(require)
            capable = [p for p in chain if required & set(p.capabilities)]
            if not capable:
                # H-15: routing failures are typed errors, never raises.
                # Mirror embed(): never silently fall back to providers
                # that can't do the job — the owner gets one clean
                # error instead of a chain of doomed attempts. Name the
                # registered providers and what they CAN do, so the gap
                # is diagnosable.
                registered = ", ".join(
                    f"{p.name}({', '.join(sorted(p.capabilities)) or 'none'})"
                    for p in chain) or "none"
                return LLMResponse(
                    text="",
                    error=(
                        f"no registered provider supports "
                        f"{', '.join(sorted(required))}; "
                        f"registered: {registered}"),
                    failure_class="config",
                )
            chain = capable
        if not chain:
            return LLMResponse(text="", error="no providers registered")
        chain = self._apply_route(chain, route)
        if not chain:
            return LLMResponse(
                text="", error="routing rules excluded every provider",
                failure_class="config")
        # Budget gate, after the chain is known: a capped router returns
        # a typed error instead of spending, and an unconfigured budget
        # in required mode blocks spendable chains (zero-cost chains
        # are exempt — see _budget_block).
        chain, blocked = self._budget_filter(operation, chain)
        if blocked is not None:
            return blocked
        allow_fallbacks = True if route is None \
            else bool(route.get("allow_fallbacks", True))
        # Gate priority: explicit argument → route knob → this turn's
        # contextvar (brain/runtime) → urgency spelling → standard.
        if gate_priority is None and route:
            gate_priority = route.get(
                "gate_priority", route.get("priority"))
        resolved_gate_priority = normalize_gate_priority(
            gate_priority if gate_priority is not None
            else current_gate_priority(), urgency=urgency)

        self.stats["calls"] += 1
        attempted = 0
        failed: list[tuple[str, str]] = []  # (provider name, error) in attempt order
        skipped: list[str] = []  # capable providers never attempted, with reason
        trace: list[dict[str, Any]] = []  # per-attempt routing trace
        last = LLMResponse(text="", error="no attempt made")
        learning = self._learning  # read once; a detach mid-dispatch is harmless
        for provider in chain:
            health = self._health[provider.name]
            if not health.available(self._clock()):
                skipped.append(f"{provider.name} (cooling down)")
                continue
            # Consent gate (AA-34): a hosted provider with no recorded
            # grant for this data kind is skipped BEFORE any byte can
            # reach it; failover continues to the next provider, and
            # the skip is named in the honest terminal error when
            # nothing was attempted. Local providers always pass.
            if self._consent_ledger is not None:
                denial = self._consent_denial(
                    provider.name,
                    _CONSENT_DATA_KINDS.get(operation, "chat_history"))
                if denial:
                    self._consent_skips += 1
                    skipped.append(f"{provider.name} (consent: {denial})")
                    continue
            # Circuit breaker gate: an open breaker rejects without touching
            # the dependency; a half-open breaker admits probes within the
            # probe budget — a recovering provider must not absorb the whole
            # fleet's traffic at once.
            probing = False
            if health.breaker is not None:
                try:
                    health.breaker.before_call()
                except CircuitOpen:
                    skipped.append(f"{provider.name} (circuit open)")
                    continue
                if health.breaker.state == CircuitBreaker.HALF_OPEN:
                    with self._lock:
                        in_flight = self._half_open_probes.get(provider.name, 0)
                        if in_flight >= self.half_open_probe_budget:
                            continue
                        self._half_open_probes[provider.name] = in_flight + 1
                    probing = True
            # Provider gate: queue HERE, not at the provider's rate
            # limiter.  Health/consent/breaker already passed; health
            # is re-checked after admission so a provider that began
            # cooling while this call queued is skipped, not hit.
            # Latency starts at admission — queue wait is gate
            # metrics, never provider latency.
            response = None
            failure_class = ""
            gate_wait_s = 0.0
            attempt_start = self._clock()
            try:
                with self.provider_gate.slot(
                        provider.name,
                        resolved_gate_priority) as gate_wait_s:
                    if not health.available(self._clock()):
                        skipped.append(
                            f"{provider.name} (cooling down)")
                    else:
                        attempted += 1
                        attempt_start = self._clock()
                        response, failure_class = \
                            self._attempt_with_rotation(provider, call)
            finally:
                if probing:
                    with self._lock:
                        self._half_open_probes[provider.name] = max(
                            0, self._half_open_probes.get(provider.name, 1) - 1)
            if response is None:
                continue
            latency_ms = (self._clock() - attempt_start) * 1000.0
            if response.ok:
                self._note_success(provider.name, latency_ms)
                trace.append({"provider": provider.name, "ok": True,
                              "latency_ms": round(latency_ms, 1),
                              "gate_wait_s": round(gate_wait_s, 4),
                              "error": ""})
                response.route_trace = list(trace)
                if learning is not None:
                    self._note_learning(
                        operation, provider.name, success=True,
                        latency_s=latency_ms / 1000.0,
                    )
                # Per-call cost logging (build-map #18): metered spend for
                # the call that just succeeded.  Best-effort and silent —
                # it must never add latency or break the hot path.
                log_llm_call(
                    provider.name,
                    response.model or getattr(provider, "model_id", "") or "",
                    response,
                    tier=tier or "",
                    operation=operation,
                    path=self._cost_log_path,
                )
                # Cost-adaptive ledger: feed this call's actuals in.
                self._adaptive_record(operation, response)
                if failed:
                    # A failover happened: the response must say WHICH
                    # provider failed and WHAT fallback served it — the
                    # final answer alone would hide the degradation.
                    self.stats["failovers"] += 1
                    response.degraded = True
                    response.failed_providers = [name for name, _ in failed]
                    response.fallback_note = (
                        "; ".join(f"{name} failed ({err})" for name, err in failed)
                        + f"; served by {provider.name}"
                    )
                    _log.warning(
                        "provider failover for %s: %s",
                        operation,
                        response.fallback_note,
                    )
                return response
            self._note_failure(provider.name, response.error)
            failed.append((provider.name, response.error or "unknown error"))
            trace.append({"provider": provider.name, "ok": False,
                          "latency_ms": round(latency_ms, 1),
                          "gate_wait_s": round(gate_wait_s, 4),
                          "error": response.error or "unknown error"})
            last = response
            if learning is not None:
                self._note_learning(
                    operation, provider.name, success=False,
                    latency_s=latency_ms / 1000.0,
                    error=response.error or "unknown error",
                )
            if not allow_fallbacks:
                break

        self.stats["failures"] += 1
        if attempted == 0:
            if skipped:
                # Honest failure: name the capable providers that were
                # skipped and why — never blame a wrong-capability
                # provider (e.g. OCR) that was never eligible.
                last.error = (
                    f"no {operation} provider available: "
                    f"{', '.join(skipped)}; all providers are cooling down"
                )
            else:
                last.error = "all providers are cooling down"
        # Even a total failure reports the whole attempt chain.
        last.failed_providers = [name for name, _ in failed]
        last.route_trace = list(trace)
        if failed:
            chain_note = "; ".join(f"{name} failed ({err})" for name, err in failed)
            last.fallback_note = (f"{chain_note}; no provider served this call"
                                  if not last.fallback_note else last.fallback_note)
        # Typed failure class on the terminal response, so the brain and
        # callers recover the RIGHT way (shrink context vs back off vs
        # report a bad key) instead of guessing from the message text.
        if last.error and not last.failure_class:
            from .failures import classify_failure
            try:
                last.failure_class = classify_failure(last.error).failure_class.value
            except Exception:  # noqa: BLE001 — tagging never breaks the call
                pass
        # Total brain failure is operator-visible: emit a bus event so
        # monitoring/alerting sees it, not just the caller's error text.
        try:
            bus = getattr(self, "bus", None)
            if bus is not None:
                bus.emit(
                    "llm.brain_down",
                    operation=operation,
                    attempted=attempted,
                    failed_providers=[name for name, _ in failed],
                    error=last.error or "",
                )
        except Exception as exc:  # noqa: BLE001 — telemetry never breaks dispatch
            record_failure("router.brain_down_emit", exc)
        return last

    def _note_success(self, name: str, latency_ms: float = 0.0) -> None:
        health = self._health.get(name)
        if health is not None:
            health.record_success(latency_ms)
            if health.breaker is not None:
                # A success closes the breaker — including after a half-open
                # probe, which is how a recovered provider rejoins rotation.
                health.breaker.record_success()
        # Error-budget heartbeat: feeds real success ratios (not failure-only).
        try:
            from ..core.error_system import heartbeat
            heartbeat(f"llm/{name}", True)
        except Exception as exc:  # noqa: BLE001 - telemetry never breaks routing
            record_failure("router.note_success_heartbeat", exc)

    def _note_failure(self, name: str, error: str) -> None:
        from .failures import FailureClass, classify_failure

        health = self._health.get(name)
        if health is None:
            return
        # Typed failure, typed recovery.  The old code treated every
        # failure the same (substring "429" check + exponential cooldown);
        # the taxonomy distinguishes rate-limit vs auth vs context-overflow
        # vs network, each with the RIGHT recovery:
        #
        # * context_overflow is a CALLER-side bug (prompt too big) — never
        #   park the provider for it, and never feed the breaker.  The
        #   brain shrinks the context and retries instead.
        # * auth/config are not transient — park long, stop burning quota.
        # * rate limits keep the long backoff; everything else the classic
        #   threshold → exponential path.
        info = classify_failure(error)
        fc = info.failure_class
        health.failure_class = fc.value
        consecutive = health.consecutive_failures + 1  # this failure included
        feed_breaker = True
        if fc is FailureClass.CONTEXT_OVERFLOW:
            cooldown = 0.0
            feed_breaker = False
        elif fc in (FailureClass.AUTH, FailureClass.CONFIG):
            base = max(self.auth_cooldown_seconds, self.cooldown_seconds)
            steps = max(0, consecutive - 1)
            cooldown = min(self.max_cooldown_seconds, base * (2.0 ** steps))
            cooldown = max(1.0, cooldown * random.uniform(0.9, 1.1))
        elif fc is FailureClass.RATE_LIMITED:
            base, steps = self.rate_limit_cooldown_seconds, max(0, consecutive - 1)
            cooldown = min(self.max_cooldown_seconds, base * (2.0 ** steps))
            cooldown = max(1.0, cooldown * random.uniform(0.9, 1.1))
        elif consecutive >= self.failure_threshold:
            base, steps = self.cooldown_seconds, consecutive - self.failure_threshold
            cooldown = min(self.max_cooldown_seconds, base * (2.0 ** steps))
            cooldown = max(1.0, cooldown * random.uniform(0.9, 1.1))
        else:
            cooldown = 0.0
        health.record_failure(error, cooldown, now=self._clock())
        # Error-budget heartbeat: feeds real failure ratios.
        try:
            from ..core.error_system import heartbeat
            heartbeat(f"llm/{name}", False)
        except Exception as exc:  # noqa: BLE001 - telemetry never breaks routing
            record_failure("router.note_failure_heartbeat", exc)
        if health.breaker is not None:
            if cooldown > 0:
                health.breaker.reset_timeout = cooldown
            if feed_breaker:
                health.breaker.record_failure()

        # Call repair hooks with cooldown
        now = self._clock()
        if isinstance(self.repair_hooks, dict):
            for hook_name, hook in self.repair_hooks.items():
                last_time = self._last_repair_time.get(hook_name, 0.0)
                if now - last_time >= self.repair_cooldown_seconds:
                    try:
                        hook()
                        self._last_repair_time[hook_name] = now
                        self.stats["repairs"] += 1
                    except Exception as exc:  # noqa: BLE001
                        record_failure("router.repair_hook_dict", exc)
        else:
            for hook in self.repair_hooks:
                try:
                    hook(name, error)
                    self.stats["repairs"] += 1
                except Exception as exc:  # noqa: BLE001
                    record_failure("router.repair_hook_list", exc)

    # ── introspection ────────────────────────────────────────────────────────
    def probe(self, timeout: float = 10.0) -> dict[str, bool]:
        """Cheap liveness check across the chain."""
        results: dict[str, bool] = {}
        for provider in self._chain():
            try:
                results[provider.name] = bool(provider.health())
            except Exception as exc:  # noqa: BLE001
                record_failure("router.probe_health", exc)
                results[provider.name] = False
        return results

    def stats_snapshot(self) -> dict[str, Any]:
        with self._lock:
            snapshot = {
                **self.stats,
                "active": self._active,
                "chain": [p.name for p in self._providers],
                "health": {n: h.to_dict(self._clock())
                           for n, h in self._health.items()},
                "provider_gate": self.provider_gate.stats(),
                "budget_mode": self.budget_mode,
                "budget_configured": self._budget_configured,
                "daily_budget_usd": self.daily_budget_usd,
            }
        if self.daily_budget_usd > 0:
            try:
                now = time.time()
                day_start = now - (now % 86400)
                snapshot["budget"] = self._cost_log().budget_report(
                    self.daily_budget_usd, day_start)
            except Exception as exc:  # noqa: BLE001
                record_failure("router.snapshot_budget", exc)
        if self.adaptive_budget is not None:
            try:
                snapshot["adaptive_budget"] = self.adaptive_budget.status()
            except Exception as exc:  # noqa: BLE001
                record_failure("router.snapshot_adaptive", exc)
        return snapshot

    def reset_cooldowns(self) -> None:
        with self._lock:
            for health in self._health.values():
                health.cooldown_until = 0.0
                health.consecutive_failures = 0
                if health.breaker is not None:
                    health.breaker.reset()
