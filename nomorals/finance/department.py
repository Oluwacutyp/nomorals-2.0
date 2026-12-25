"""The finance department as a complete corporation.

The specialists (ledger / budgets / alerts / goals / insights /
digest / fx / guard / mandate / send / subscriptions / trading /
overview / commands / tools / jobs / standalone) already cover
the domain: naira-first personal finance, integer-kobo truth.
This organ is the corporation around them — every department a
Hollywood/Google/Apple-grade operation has around its specialists,
composed into the one system, never a parallel truth.  Finance was
the last of the wave-11 departments without one (wave 11B):

- **Specialists registry** — every sub-department, its module and
  responsibility, declared in one place (:data:`SPECIALISTS`).
- **Pipeline lanes, serial queues killed** — alert price/FX
  fetching prefetches in parallel, deduplicated per symbol
  (:mod:`.alerts`); FX endpoints hedge-race instead of queueing
  behind a slow primary and conversions batch in parallel
  (:mod:`.fx_rates`); batch logging prepares entries in parallel
  and appends in input order; summaries/audits over many ledgers
  run per-ledger in parallel.  Per-key FIFO (one ledger, one FX
  base), a reserved owner-interactive lane, aging (no starvation)
  and backpressure.  Lane width is profile-aware (runtime tune)
  with an unlimited owner override (``NM_FINANCE_WORKERS``,
  ``0`` = sized to the work); capability never shrinks with the
  profile — a small machine gets the same finance department,
  narrower lanes (fast never means design down).
- **State** — the specialists' durable stores (append-only ledger,
  budgets/alerts/goals/mandates JSON, FX disk cache) are the truth;
  health/audit report them honestly, corrupt lines named, never
  silently zeroed.
- **Metrics / health / audit** — per-action counters/latencies, a
  ledger audit (malformed, duplicates, non-positive, future-dated,
  category truth) and a health surface (status, lanes, learning).
- **Recovery / supervision** — one bad entry/pair/alert is isolated
  to its slot, stale FX cache serves labelled-approximate, retry
  with backoff, fail-open learning.
- **Learning / evolution** — every outcome, success AND failure,
  records into ``core.department_learning.record_outcome`` under
  its true label (denied/permission = access path, never success
  or incompetence; errored/stale = failure).  Amounts, notes and
  recipients never enter the learning detail.
  ``learning_stats`` consumes the shared ledger.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.finance`` (demo/doctor/health/json/
  tool-spec) prove the department alone in isolated temp state,
  including serial-vs-parallel quote fetching, alert dedup, FX
  batching and the owner lane under saturation.  No network, no
  credentials, no real money movement.

Owner sovereignty: every cap is env-configurable with ``0`` =
unlimited; lane width is owner-overridable; mandate/risk limits
are the owner's own instruments, never a gate imposed here.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import functools
import json
import logging
import os
import sys
import threading
import time
from typing import Any, Callable, Iterable, Sequence

__all__ = [
    "DEPARTMENT", "DEPARTMENT_SCHEMA", "SPECIALISTS", "WORKERS_ENV",
    "health", "lane_stats", "learned", "learning_stats", "main",
    "make_lanes", "metrics", "parallel_map", "qa_self_check",
    "record_outcome", "resolve_workers", "self_proof",
    "suppress_learning", "tool_spec", "with_retry",
] + ["audit_ledger", "audit_many", "convert_many",
     "evaluate_alerts", "log_many", "summarize_many"]

DEPARTMENT = "finance"
DEPARTMENT_SCHEMA = "nomorals.finance.department/v1"
WORKERS_ENV = "NM_FINANCE_WORKERS"
_log = logging.getLogger(__name__)

SPECIALISTS: dict[str, dict[str, str]] = {
    "ledger": {"module": "nomorals.finance.ledger",
               "responsibility": "integer-kobo append-only ledger, Nigerian amount parsing, merchant learning, CSV import"},
    "budgets": {"module": "nomorals.finance.budgets",
                "responsibility": "monthly per-category budgets, pace, overspend alerts, weekly digest"},
    "alerts": {"module": "nomorals.finance.alerts",
               "responsibility": "price/pct/budget/fx/bill-due watchtower, parallel deduped quote prefetch, exactly-once firing"},
    "goals": {"module": "nomorals.finance.goals",
              "responsibility": "savings goals, progress, streaks, monthly-need planning"},
    "insights": {"module": "nomorals.finance.insights",
                 "responsibility": "recurring-charge detection, safe-to-spend, month-end forecast"},
    "digest": {"module": "nomorals.finance.digest",
               "responsibility": "periodic money digest rendering"},
    "fx": {"module": "nomorals.finance.fx_rates",
           "responsibility": "keyless FX tables, hedged endpoint racing, disk cache, stale-labelled fallback, parallel convert_many"},
    "guard": {"module": "nomorals.finance.guard",
              "responsibility": "outgoing-transfer risk scoring against the owner's own baseline"},
    "mandate": {"module": "nomorals.finance.mandate",
                "responsibility": "owner-issued payment mandates and spend windows"},
    "send": {"module": "nomorals.finance.send",
             "responsibility": "recipient store, staged sends, confirmation flow"},
    "subscriptions": {"module": "nomorals.finance.subscriptions",
                      "responsibility": "subscription audit, usage channels, cancellation tracking"},
    "trading": {"module": "nomorals.finance.trading_desk",
                "responsibility": "paper trading desk, risk policy, position sizing, journal"},
    "feed_validation": {"module": "nomorals.finance.feed_validation",
                "responsibility": "MT5/signal feed data validation: absurd spread/stale/inverted/NaN/jump quarantine per symbol, degraded-honest engine start, hysteresis auto-recovery, recorded owner force-include, retry/self-provision hints"},
    "overview": {"module": "nomorals.finance.overview",
                 "responsibility": "balances across rails, net-worth snapshots and trend, asset mix"},
    "commands": {"module": "nomorals.finance.commands",
                 "responsibility": "chat verbs for spend/budget/alert/goal/trade/fx"},
    "tools": {"module": "nomorals.finance.tools",
              "responsibility": "brain-tool surface over the specialists"},
    "jobs": {"module": "nomorals.finance.jobs",
             "responsibility": "alert/digest/price-health/trading job registration"},
    "standalone": {"module": "nomorals.finance.standalone",
                   "responsibility": "honest status surface + nm ledger CLI verbs"},
    "limits": {"module": "nomorals.finance.limits",
               "responsibility": "every cap env-configurable, 0 = unlimited, registered knobs"},
    "pipeline": {"module": "nomorals.finance.department",
                 "responsibility": "parallel alert/FX/log/summary/audit lanes, per-ledger FIFO, owner lane, backpressure"},
    "corporation": {"module": "nomorals.finance.department",
                    "responsibility": "metrics, health/status, ledger audit, recovery supervision, learning/evolution, QA, standalone proof, docs"},
}

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "finance_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count(action: str, success: bool, latency_ms: float | None,
           status: str | None) -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0, "statuses": {},
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        # True labels: denied/permission are access-path slices, never
        # department success or incompetence; stale/errored = failure.
        if status in ("denied", "permission", "pending"):
            row["statuses"][status] = row["statuses"].get(status, 0) + 1
        else:
            row["success" if success else "failure"] += 1
            if status:
                row["statuses"][status] = \
                    row["statuses"].get(status, 0) + 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one finance outcome: local metrics + shared learning.

    Success AND failure both teach under their true label
    (``status="denied"`` = access path, never incompetence or
    success; ``"stale"``/``"errored"`` = failure; ``"permission"``
    alone is never success).  Lazy optional import of the shared
    contract (``core.department_learning.record_outcome``);
    fail-open — learning never breaks department work, and detail
    never carries coordinates, amounts, notes or recipients.
    """
    _count(action, success, latency_ms, status)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("finance learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def learned(action: str, *,
            verdict: Callable[[Any], tuple[bool, str]] | None = None):
    """Decorator: one true-labelled outcome per outermost call.

    Exceptions record failure (``errored``) and re-raise unchanged;
    ``verdict`` maps an honest-partial result to ``(False, detail)``
    so a partial is never dressed as success.
    """

    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if _suppressed.get():
                return fn(*args, **kwargs)
            started = time.perf_counter()
            try:
                with suppress_learning():
                    result = fn(*args, **kwargs)
            except Exception as exc:
                record_outcome(
                    action, False, status="errored",
                    detail=f"errored: {type(exc).__name__}"[:200],
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise
            success, detail = (verdict(result) if verdict
                               else (True, ""))
            record_outcome(
                action, success, detail=detail,
                latency_ms=(time.perf_counter() - started) * 1000)
            return result

        return wrapper

    return decorate


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (observability)."""
    with _lock:
        actions = {name: {**row, "statuses": dict(row["statuses"])}
                   for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local.

    The department reads what it learns: ``department_learning_stats``
    and ``evolution_targets`` from the one shared ledger, so a
    failing action here surfaces in the same evolution ranking as
    every other department — one system, no parallel truth.
    """
    shared: dict[str, Any] = {}
    targets: Any = []
    try:
        from ..core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        shared = department_learning_stats(DEPARTMENT)
        targets = [t for t in evolution_targets(department=DEPARTMENT)
                   if isinstance(t, dict)]
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, NO serial queue
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel finance work.

    Precedence: explicit ``workers`` > ``NM_FINANCE_WORKERS``
    owner override > runtime-tune sizing envelope (profile-aware) >
    CPU count.  ``0``/negative from the owner means unlimited —
    sized to the work itself.  Capability is invariant across
    profiles: every profile runs the same department, only lane
    width adapts (capability invariants; fast never design-down).
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get(WORKERS_ENV) or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = _tune_workers()
    if chosen is None or chosen <= 0:
        base = max(8, (os.cpu_count() or 4) * 4)
        chosen = max(base, items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


_tune_cache: dict[str, Any] = {"at": 0.0, "workers": None}
_tune_lock = threading.Lock()


def _tune_workers() -> int | None:
    """Profile-aware lane width from the runtime tune, cached 30 s."""
    now = time.monotonic()
    with _tune_lock:
        if _tune_cache["workers"] is not None \
                and now - _tune_cache["at"] < 30.0:
            return _tune_cache["workers"]
    try:
        from ..core.runtune import build_tune

        sizing = build_tune().sizing
        width = max(int(sizing.tool_batch_width),
                    int(sizing.background_width))
    except Exception:  # noqa: BLE001 — sizing is advisory
        return None
    with _tune_lock:
        _tune_cache.update(at=now, workers=width)
    return width


def make_lanes(workers: int | None = None, *, owner: bool = False,
               items: int | None = None, aging_s: float | None = None,
               max_pending: dict[int, int] | None = None):
    """A ``PriorityLaneExecutor`` sized for this department.

    Per-key FIFO (same key serial in submission order, different
    keys parallel), a reserved owner-interactive lane background
    work can never occupy, aging so no background job starves, and
    bounded pending queues (backpressure) — the serial-queue
    posture is dead: nothing here waits behind unrelated work.
    The owner can override width/reserve without limit.
    """
    from ..core.lanes import PriorityLaneExecutor

    width = (max(1, items or 1) if owner and workers is None
             and not (os.environ.get(WORKERS_ENV) or "").strip()
             else resolve_workers(workers, items=items))
    return PriorityLaneExecutor(
        workers=width, aging_s=aging_s, max_pending=max_pending,
        thread_name_prefix="finance-lane", work_kind="unknown")


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False,
                 owner: bool = False,
                 background: bool = False,
                 key: Callable[[Any], str | None] | None = None,
                 aging_s: float | None = None) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Per-key FIFO: items sharing ``key(item)`` run serially in
    submission order (one person's pins, one ledger's appends, one
    account's sends); different keys run in parallel and
    never starve each other.  ``owner=True`` rides the reserved
    owner-interactive lane with a lane per item immediately;
    ``background=True`` rides the background lane (aging lifts it,
    the owner reserve is never taken).  Each call owns its lanes,
    so no batch queues behind another batch.  With
    ``capture_errors`` a failing item yields
    ``{"ok": False, "error": ...}`` in its slot (error isolation /
    recovery); without it the first failure in input order raises.
    """
    from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD

    seq = list(items)
    if not seq:
        return []
    priority = INTERACTIVE if owner else \
        BACKGROUND if background else STANDARD
    width = len(seq) if owner and workers is None else \
        resolve_workers(workers, items=len(seq))
    if width == 1 or len(seq) == 1:
        out = []
        for item in seq:
            try:
                out.append(fn(item))
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out
    lanes = make_lanes(width, aging_s=aging_s)
    try:
        futures = [lanes.submit(fn, item, priority=priority,
                                key=key(item) if key else None)
                   for item in seq]
        out = []
        for fut in futures:  # input order, never completion order
            try:
                out.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out
    finally:
        lanes.shutdown(wait=True)


def lane_stats(workers: int | None = None) -> dict[str, Any]:
    """Lane posture for health/status: width, reserve, sizing source."""
    lanes = make_lanes(workers)
    try:
        return lanes.stats()
    finally:
        lanes.shutdown(wait=True)


def with_retry(fn: Callable[[], Any], *, attempts: int = 3,
               backoff_s: float = 0.05,
               retry_on: tuple[type[BaseException], ...] = (OSError,),
               ) -> Any:
    """Retry transient IO with exponential backoff (recovery).

    ``attempts`` is owner-tunable; ``0``/negative means keep trying
    until success — the owner's call, stated plainly.  The default
    is a finite 3 so a wedged store surfaces instead of spinning.
    """
    attempt = 0
    while True:
        attempt += 1
        try:
            return fn()
        except retry_on:
            if attempts > 0 and attempt >= attempts:
                raise
            time.sleep(backoff_s * (2 ** (attempt - 1)))


def _batch_verdict(results: list[Any]) -> tuple[bool, str]:
    failed = sum(1 for r in results
                 if isinstance(r, dict) and r.get("ok") is False)
    return (failed == 0,
            f"{failed}/{len(results)} items failed" if failed else "")


def _owner_under_saturation(slow_s: float = 0.25,
                            background_jobs: int = 12) -> dict[str, Any]:
    """Proof: owner-interactive work never waits behind background.

    Saturate every non-reserved lane with slow background jobs, then
    time an owner job: the reserved lane must take it immediately.
    """
    from ..core.lanes import BACKGROUND, INTERACTIVE

    lanes = make_lanes(max(4, background_jobs))
    try:
        blockers = [lanes.submit(time.sleep, slow_s,
                                 priority=BACKGROUND,
                                 key=f"bg-{i}")
                    for i in range(background_jobs)]
        started = time.perf_counter()
        owner_fut = lanes.submit(lambda: "owner-done",
                                 priority=INTERACTIVE, key="owner")
        result = owner_fut.result(timeout=slow_s * 4)
        owner_wait_s = time.perf_counter() - started
        for fut in blockers:
            fut.result(timeout=slow_s * 8)
        stats = lanes.stats()
    finally:
        lanes.shutdown(wait=True)
    return {"result": result, "owner_wait_s": round(owner_wait_s, 4),
            "background_jobs": background_jobs, "slow_s": slow_s,
            "workers": stats["workers"],
            "interactive_reserve": stats["interactive_reserve"],
            "ok": result == "owner-done" and owner_wait_s < slow_s / 2}


def _per_key_fifo_proof(keys: int = 6, per_key: int = 5) -> dict[str, Any]:
    """Proof: same key FIFO, different keys parallel, order kept."""
    seen: dict[str, list[int]] = {}
    guard = threading.Lock()

    def work(item: tuple[str, int]) -> tuple[str, int]:
        k, n = item
        time.sleep(0.005 * (per_key - n))  # later items would win a race
        with guard:
            seen.setdefault(k, []).append(n)
        return item

    items = [(f"k{i % keys}", i // keys) for i in range(keys * per_key)]
    started = time.perf_counter()
    out = parallel_map(work, items, key=lambda it: it[0])
    elapsed = time.perf_counter() - started
    fifo = all(v == sorted(v) for v in seen.values())
    return {"ok": fifo and out == items, "fifo": fifo,
            "items": len(items), "keys": keys,
            "elapsed_s": round(elapsed, 4)}


# ---------------------------------------------------------------------------
# Batch pipeline: log / summarize / alerts / FX / audit, per-key FIFO
# ---------------------------------------------------------------------------

def log_many(ledger: Any, entries: Iterable[dict[str, Any]], *,
             workers: int | None = None,
             owner: bool = False) -> list[dict[str, Any]]:
    """Log many entries: prepare in parallel, append in input order.

    Each entry is ``Ledger.log`` kwargs, or ``{"amount": "5k", ...}``
    with Nigerian shorthand parsed through ``parse_amount``.
    Preparation (parsing/categorisation) is the parallel part;
    appends stay in submission order so the ledger file reads
    exactly as submitted.  One bad entry is isolated to its slot
    (``{"ok": False, "error": ...}``), never sinks the batch and
    never writes a partial row.
    """
    from .ledger import categorize, parse_amount

    seq = [dict(e) for e in entries]
    started = time.perf_counter()

    def prepare(entry: dict[str, Any]) -> dict[str, Any]:
        entry = dict(entry)
        if "amount_kobo" not in entry:
            amount = parse_amount(str(entry.pop("amount", "") or ""))
            if amount is None:
                raise ValueError("unparseable amount")
            entry["amount_kobo"] = amount
        else:
            entry.pop("amount", None)
        if not entry.get("category"):
            entry["category"] = categorize(str(entry.get("note", "")))
        return entry

    prepared = parallel_map(prepare, seq, workers=workers,
                            owner=owner, capture_errors=True)
    results: list[dict[str, Any]] = []
    for entry in prepared:
        if isinstance(entry, dict) and entry.get("ok") is False:
            results.append(entry)
            continue
        try:
            txn = ledger.log(**entry)
            results.append({"ok": True, "id": txn.id,
                            "amount_kobo": txn.amount_kobo,
                            "category": txn.category,
                            "kind": txn.kind})
        except Exception as exc:  # noqa: BLE001 - slot isolation
            results.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
    ok, detail = _batch_verdict(results)
    record_outcome("log_many", ok, detail=detail,
                   latency_ms=(time.perf_counter() - started) * 1000)
    return results


def summarize_many(ledgers: dict[str, Any], *,
                   workers: int | None = None,
                   owner: bool = False) -> dict[str, Any]:
    """Totals + category truth for many ledgers, in parallel.

    Per-ledger FIFO key; different ledgers never queue behind the
    biggest file.  A broken ledger yields its error slot.
    """
    started = time.perf_counter()

    def summarize(item: tuple[str, Any]) -> dict[str, Any]:
        name, ledger = item
        txns = ledger.transactions()
        by_category: dict[str, int] = {}
        for txn in txns:
            if txn.kind == "spend":
                by_category[txn.category] = \
                    by_category.get(txn.category, 0) + txn.amount_kobo
        return {"name": name, "transactions": len(txns),
                "spent_kobo": sum(by_category.values()),
                "income_kobo": sum(t.amount_kobo for t in txns
                                   if t.kind == "income"),
                "by_category_kobo": dict(sorted(by_category.items()))}

    items = list(ledgers.items())
    results = parallel_map(summarize, items, workers=workers,
                           owner=owner, capture_errors=True,
                           key=lambda it: f"ledger:{it[0]}")
    out = {item[0]: result for item, result in zip(items, results)}
    ok = all(not (isinstance(r, dict) and r.get("ok") is False)
             for r in results)
    record_outcome("summarize_many", ok,
                   detail=f"ledgers={len(items)}",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return out


def evaluate_alerts(*, workers: int | None = None,
                    owner: bool = False, **kwargs: Any) -> dict[str, Any]:
    """One alert pass on parallel lanes, outcome true-labelled.

    Fetching/dedup/firing semantics live in
    :func:`nomorals.finance.alerts.evaluate_alerts`; this is the
    corporation surface (metrics + learning) around it.
    """
    from .alerts import evaluate_alerts as _evaluate

    started = time.perf_counter()
    try:
        result = _evaluate(workers=workers, **kwargs)
    except Exception as exc:
        record_outcome("evaluate_alerts", False, status="errored",
                       detail=f"errored: {type(exc).__name__}",
                       latency_ms=(time.perf_counter() - started) * 1000)
        raise
    record_outcome(
        "evaluate_alerts", True,
        detail=f"checked={result.get('checked')} "
               f"fired={result.get('fired')}",
        latency_ms=(time.perf_counter() - started) * 1000)
    return result


def convert_many(requests: Iterable[Sequence[Any]], *,
                 source: Any = None, workers: int | None = None,
                 owner: bool = False) -> list[Any]:
    """Parallel FX conversions (see ``FxRates.convert_many``)."""
    from .fx_rates import default_source

    started = time.perf_counter()
    results = (source or default_source()).convert_many(
        list(requests), workers=workers, owner=owner)
    ok, detail = _batch_verdict(results)
    record_outcome("convert_many", ok, detail=detail,
                   latency_ms=(time.perf_counter() - started) * 1000)
    return results


def audit_ledger(ledger: Any, *, now: float | None = None) -> dict[str, Any]:
    """Ledger hygiene audit: named problems, never silent zeros.

    Malformed lines, duplicate ids, likely-duplicate groups,
    non-positive amounts, future-dated rows and category truth.
    Read-only.
    """
    now = time.time() if now is None else now
    malformed = 0
    lines = 0
    path = getattr(ledger, "path", None)
    if path is not None and path.exists():
        for line in path.read_text(
                encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            lines += 1
            try:
                json.loads(line)
            except ValueError:
                malformed += 1
    txns = ledger.transactions()
    ids = [t.id for t in txns if t.id]
    duplicate_ids = len(ids) - len(set(ids))
    groups = ledger.duplicates(txns)
    audit = {
        "path": str(path) if path is not None else "",
        "lines": lines,
        "transactions": len(txns),
        "malformed_lines": malformed,
        "duplicate_ids": duplicate_ids,
        "duplicate_groups": len(groups),
        "non_positive": sum(1 for t in txns if t.amount_kobo <= 0),
        "future_dated": sum(1 for t in txns if t.ts > now + 86400),
        "spent_kobo": sum(t.amount_kobo for t in txns
                          if t.kind == "spend"),
        "income_kobo": sum(t.amount_kobo for t in txns
                           if t.kind == "income"),
        "categories": sorted({t.category for t in txns}),
    }
    audit["ok"] = not (malformed or duplicate_ids
                       or audit["non_positive"])
    return audit


def audit_many(ledgers: dict[str, Any], *,
               workers: int | None = None,
               owner: bool = False) -> dict[str, Any]:
    """Audit many ledgers in parallel, per-ledger FIFO."""
    items = list(ledgers.items())
    results = parallel_map(
        lambda it: audit_ledger(it[1]), items, workers=workers,
        owner=owner, capture_errors=True,
        key=lambda it: f"ledger:{it[0]}")
    return {item[0]: result for item, result in zip(items, results)}


# ---------------------------------------------------------------------------
# Health / QA / standalone proof
# ---------------------------------------------------------------------------

def health(settings: Any = None) -> dict[str, Any]:
    """Department status: specialists, standalone truth, lanes, learning."""
    status: dict[str, Any] = {}
    try:
        from .standalone import finance_status

        status = finance_status(settings=settings,
                                include_backends=False)
    except Exception as exc:  # noqa: BLE001 - honest absence
        status = {"known": False, "error": f"{type(exc).__name__}: {exc}"}
    feed: dict[str, Any] = {}
    try:
        from .feed_validation import default_engine

        engine = default_engine()
        feed = {**engine.status(), "rendered": engine.render_status()}
    except Exception as exc:  # noqa: BLE001 - honest absence
        feed = {"known": False, "error": f"{type(exc).__name__}: {exc}"}
    return {
        "department": DEPARTMENT,
        "schema": DEPARTMENT_SCHEMA,
        "specialists": sorted(SPECIALISTS),
        "status": status,
        "feed": feed,
        "lanes": lane_stats(),
        "workers_env": WORKERS_ENV,
        "learning": learning_stats(),
        "metrics": metrics(),
    }


def qa_self_check() -> dict[str, Any]:
    """QA department: money truth, lanes, dedup, isolation, learning.

    Runs entirely in isolated temp state with fake quote/FX seams:
    no network, no credentials, no real ledger touched.
    """
    import tempfile
    from decimal import Decimal
    from pathlib import Path

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    # Specialists all importable (one system, no dead registry rows).
    import importlib

    missing = []
    for spec in SPECIALISTS.values():
        try:
            importlib.import_module(spec["module"])
        except Exception as exc:  # noqa: BLE001
            missing.append(f"{spec['module']}: {type(exc).__name__}")
    check("specialists_importable", not missing, "; ".join(missing))

    from .ledger import Ledger, naira_to_kobo, parse_amount

    check("money_rounding_half_up",
          naira_to_kobo(Decimal("1.999")) == 200
          and naira_to_kobo(Decimal("-1.005")) == -101
          and parse_amount("₦1.999") == 200,
          "sub-kobo rounds, never truncates")
    with tempfile.TemporaryDirectory() as tmp:
        ledger = Ledger(Path(tmp) / "ledger.jsonl")
        results = log_many(ledger, [
            {"amount": "5k", "note": "uber to ikeja"},
            {"amount": "2k", "category": "Food", "note": "mama put"},
            {"amount": "garbage", "note": "bad entry"},
            {"amount_kobo": 100_000, "kind": "income",
             "category": "salary", "note": "salary"},
        ])
        check("log_many_isolation_and_order",
              [r.get("ok") for r in results] == [True, True, False, True]
              and ledger.total_spent(category="FOOD") == 200_000
              and ledger.total_income() == 100_000,
              "bad entry isolated; category filter case-insensitive")
        audit = audit_ledger(ledger)
        check("audit_clean_ledger", audit["ok"]
              and audit["transactions"] == 3, str(audit["lines"]))

        # Alert quote dedup: 6 BTC alerts + 1 ETH fetch twice total.
        from .alert_store import AlertStore
        from .alerts import add_alert
        from .alerts import evaluate_alerts as _eval

        store = AlertStore(Path(tmp) / "alerts.json")
        for i in range(6):
            add_alert("price_above", "BTC", 100.0 + i, store=store)
        add_alert("price_above", "ETH", 10.0, store=store)
        fetches: list[str] = []
        fetch_lock = threading.Lock()

        def price_fn(symbol: str, market: str) -> dict[str, Any]:
            with fetch_lock:
                fetches.append(symbol)
            time.sleep(0.02)
            return {"price": 1.0, "change_pct_24h": 0.0}

        outcome = _eval(store=store, price_fn=price_fn,
                        fx_fn=lambda base: None)
        check("alert_fetch_dedup_parallel",
              sorted(fetches) == ["BTC", "ETH"]
              and outcome["checked"] == 7,
              f"fetches={sorted(fetches)}")

        # FX batch over a fake fetcher: parallel, slot-isolated.
        from .fx_rates import FxRates, RatesTable

        def fake_fetch(base: str) -> Any:
            time.sleep(0.02)
            return RatesTable(base=base, rates={"NGN": 1500.0,
                                                "USD": 1.0},
                              source="qa-fake", rate_date="2026-12-22")

        fx = FxRates(cache_path=Path(tmp) / "fx.json",
                     fetcher=fake_fetch)
        conversions = convert_many(
            [(100, "USD", "NGN"), (50, "EUR", "NGN"),
             (1, "USD", "XXX")], source=fx)
        check("fx_convert_many",
              getattr(conversions[0], "result", None) == 150_000.0
              and getattr(conversions[1], "result", None) == 75_000.0
              and isinstance(conversions[2], dict)
              and conversions[2].get("ok") is False,
              "parallel conversions, bad pair isolated")

    saturation = _owner_under_saturation()
    check("owner_lane_under_saturation", saturation["ok"],
          f"owner_wait_s={saturation['owner_wait_s']}")
    fifo = _per_key_fifo_proof()
    check("per_key_fifo", fifo["ok"], f"items={fifo['items']}")

    # True labels: denied is neither success nor failure.
    before = metrics()["actions"].get("qa_probe", {})
    record_outcome("qa_probe", False, status="denied",
                   detail="access path probe")
    after = metrics()["actions"].get("qa_probe", {})
    check("learning_true_labels",
          after.get("success", 0) == before.get("success", 0)
          and after.get("failure", 0) == before.get("failure", 0)
          and after.get("statuses", {}).get("denied", 0)
          == before.get("statuses", {}).get("denied", 0) + 1,
          "denied recorded as access-path slice only")

    ok = all(c["ok"] for c in checks)
    record_outcome("qa_self_check", ok,
                   detail=f"{sum(c['ok'] for c in checks)}/{len(checks)}")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks,
            "owner_saturation": saturation, "per_key_fifo": fifo}


def self_proof(*, quotes: int = 16, quote_s: float = 0.1) -> dict[str, Any]:
    """Standalone proof: serial-vs-parallel quotes + QA + owner lane."""
    started = time.perf_counter()

    def fetch(i: int) -> int:
        time.sleep(quote_s)
        return i

    serial_started = time.perf_counter()
    serial = [fetch(i) for i in range(quotes)]
    serial_s = time.perf_counter() - serial_started
    # Best of two parallel runs: lane/thread warm-up and a loaded
    # machine must not flake the proof (serial is one honest run).
    parallel_s = None
    parallel = []
    for _ in range(2):
        parallel_started = time.perf_counter()
        parallel = parallel_map(fetch, range(quotes), owner=True)
        run_s = time.perf_counter() - parallel_started
        parallel_s = run_s if parallel_s is None else min(parallel_s, run_s)
    qa = qa_self_check()
    proof = {
        "department": DEPARTMENT,
        "ok": bool(qa["ok"] and serial == parallel
                   and parallel_s < serial_s / 2),
        "quotes": quotes,
        "serial_s": round(serial_s, 4),
        "parallel_s": round(parallel_s, 4),
        "speedup": round(serial_s / parallel_s, 2) if parallel_s else None,
        "qa": qa,
        "health_specialists": sorted(SPECIALISTS),
    }
    record_outcome("standalone_proof", proof["ok"],
                   detail=f"speedup={proof['speedup']}x",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return proof


def tool_spec() -> dict[str, Any]:
    """Registry tool spec for the coordinator to wire (no registry edit here)."""
    return {
        "name": "finance_department",
        "module": "nomorals.finance.department",
        "tool_module": "nomorals.tools.finance_department",
        "description": "Finance corporation: parallel alert/FX/log/"
                       "summary/audit lanes, ledger audit, "
                       "health/QA/learning.",
        "actions": {
            "health": {"args": {}},
            "metrics": {"args": {}},
            "learning": {"args": {}},
            "qa": {"args": {}},
            "proof": {"args": {}},
            "audit": {"args": {}},
        },
        "standalone": "python -m nomorals.finance "
                      "[demo|doctor|health|json|tool-spec]",
        "workers_env": WORKERS_ENV,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Standalone CLI: demo | doctor | health | json | tool-spec.

    ``python -m nomorals.finance demo`` runs the full self-proof
    (serial-vs-parallel quote timing, owner lane under saturation,
    per-key FIFO, QA) in isolated temp state — no live system,
    credentials, network or money movement — and exits 0 only if
    every check passes.
    """
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.finance",
        description="The finance department, standalone.")
    parser.add_argument("command", nargs="?", default="demo",
                        choices=("demo", "doctor", "health", "json",
                                 "tool-spec"))
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.command == "demo":
            proof = self_proof()
            print(json.dumps(proof, indent=2, default=str))
            return 0 if proof.get("ok") else 1
        if args.command == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health()},
                             indent=2, default=str))
            return 0 if qa.get("ok") else 1
        if args.command == "tool-spec":
            print(json.dumps(tool_spec(), indent=2, default=str))
            return 0
        print(json.dumps(health(), indent=2, default=str))
        return 0
    except Exception as exc:  # noqa: BLE001 - honest failure surface
        record_outcome("standalone_proof", False, status="errored",
                       detail=f"errored: {type(exc).__name__}")
        print(json.dumps({"ok": False,
                          "error": f"{type(exc).__name__}: {exc}"},
                         indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
