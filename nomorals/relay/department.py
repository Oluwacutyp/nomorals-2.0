"""The relay department as a complete corporation.

The specialists (content / store / engine / surface / cli / config
/ jobs / github) already cover the domain: Discord tickets filed
as GitHub issues, comments and state relayed back exactly once.
This organ is the corporation around them — every department a
Hollywood/Google/Apple-grade operation has around its specialists,
composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  responsibility, declared in one place (:data:`SPECIALISTS`).
- **Pipeline lanes, serial queue killed** — ``sync_all`` no longer
  walks tickets one at a time behind the slowest GitHub call:
  tickets sync on ``PriorityLaneExecutor`` lanes, per-ticket and
  per-origin-chat FIFO (posts to one channel stay ordered),
  different tickets/chats in parallel, a reserved
  owner-interactive lane, aging (no starvation) and backpressure.
  Issue+comments fetch concurrently; open/comment/close/pending
  delivery batch the same way.  Lane width is profile-aware
  (runtime tune) with an unlimited owner override
  (``NM_RELAY_WORKERS``, ``0`` = sized to the work); capability
  never shrinks with the profile.
- **State** — the ticket store hardened: schema version +
  migration, ref/issue indexes (no serial scans), thread-safe
  atomic writes (unique tmp), copy-on-read so parallel lanes
  never mutate each other's links, corrupt-file quarantine with
  a named degraded reason instead of silent empty overwrite.
- **Metrics / health / audit** — per-action counters, board
  stats, a store audit (duplicates, failed, pending, stale) and
  a health surface (store, lanes, learning, config).
- **Recovery / supervision** — one dead ticket never sinks a
  sync, failed filings refile explicitly, pending posts deliver
  on the next lane run, retry with backoff, fail-open learning.
- **Learning / evolution** — every outcome, success AND failure,
  records into ``core.department_learning.record_outcome`` under
  its true label (a refused create is failure, never dressed as
  filed).  ``learning_stats`` consumes the shared ledger.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.relay`` (demo/doctor/health/
  json/tool-spec) prove the department alone against a fake
  GitHub seam, including serial-vs-parallel sync timing and the
  owner lane under saturation.  No network, no credentials.

Owner sovereignty: every cap is env-configurable with ``0`` =
unlimited; lane width is owner-overridable; nothing here filters
or refuses the owner's tickets.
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
from typing import Any, Callable, Iterable, Optional, Sequence

__all__ = [
    "DEPARTMENT", "DEPARTMENT_SCHEMA", "SPECIALISTS", "WORKERS_ENV",
    "health", "lane_stats", "learned", "learning_stats", "main",
    "make_lanes", "metrics", "parallel_map", "qa_self_check",
    "record_outcome", "resolve_workers", "self_proof",
    "suppress_learning", "tool_spec", "with_retry",
] + ["audit_store", "board_stats", "close_many",
    "deliver_pending_many", "open_many", "post_many",
    "refile_failed", "sync_many"]

DEPARTMENT = "relay"
DEPARTMENT_SCHEMA = "nomorals.relay.department/v1"
WORKERS_ENV = "NM_RELAY_WORKERS"
_log = logging.getLogger(__name__)

SPECIALISTS: dict[str, dict[str, str]] = {
    "content": {"module": "nomorals.relay.content",
                "responsibility": "issue title/body shape, submission marker, @-mention neutralisation"},
    "store": {"module": "nomorals.relay.store",
              "responsibility": "durable ticket-link store: schema+migration, ref/issue indexes, quarantine recovery, thread-safe atomic writes"},
    "engine": {"module": "nomorals.relay.relay",
               "responsibility": "Discord<->GitHub loop: open/comment/sync/close, exactly-once comments, parallel sync lanes"},
    "surface": {"module": "nomorals.relay.surface",
                "responsibility": "/ticket chat surface, ticket board rendering, engine/store builders"},
    "cli": {"module": "nomorals.relay.cli",
            "responsibility": "nm relay console surface"},
    "config": {"module": "nomorals.relay.config",
               "responsibility": "every cap env-configurable, 0 = unlimited, registered caps"},
    "jobs": {"module": "nomorals.relay.jobs",
             "responsibility": "hourly sync tick registration, overlap-skip supervision"},
    "github": {"module": "nomorals.relay.github",
               "responsibility": "GitHub client seam + honest not-connected reason"},
    "pipeline": {"module": "nomorals.relay.department",
                 "responsibility": "parallel sync/open/comment/close lanes, per-ticket and per-chat FIFO, owner lane, backpressure"},
    "corporation": {"module": "nomorals.relay.department",
                    "responsibility": "metrics, health/status, store audit, recovery supervision, learning/evolution, QA, standalone proof, docs"},
}

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "relay_learning_suppressed", default=0)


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
    """Record one relay outcome: local metrics + shared learning.

    Success AND failure both teach under their true label
    (``status="denied"`` = access path, never incompetence or
    success; ``"stale"``/``"errored"`` = failure; ``"permission"``
    alone is never success).  Lazy optional import of the shared
    contract (``core.department_learning.record_outcome``);
    fail-open — learning never breaks department work, and detail
    never carries coordinates, ticket bodies or command text.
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
        _log.debug("relay learning record unavailable: %s", exc)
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
    """Lane width for parallel relay work.

    Precedence: explicit ``workers`` > ``NM_RELAY_WORKERS``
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
        thread_name_prefix="relay-lane", work_kind="unknown")


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False,
                 owner: bool = False,
                 background: bool = False,
                 key: Callable[[Any], str | None] | None = None,
                 aging_s: float | None = None) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Per-key FIFO: items sharing ``key(item)`` run serially in
    submission order (one person's pins, one ticket's posts, one
    console session's commands); different keys run in parallel and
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
# Batch pipeline: sync / open / comment / close / pending, per-key FIFO
# ---------------------------------------------------------------------------

def sync_many(engine: Any, store: Any, refs: Iterable[str] | None = None,
              *, workers: int | None = None,
              owner: bool = False) -> dict[str, Any]:
    """Sync tickets in parallel lanes (the serial sync_all, killed).

    ``refs=None`` syncs every open ticket.  Per-ticket FIFO and
    per-origin-chat FIFO (posts to one channel stay ordered);
    different tickets/chats never wait behind the slowest GitHub
    call.  One dead ticket is isolated to its result slot.
    """
    started = time.perf_counter()
    result = engine.sync_all(store, refs=refs, workers=workers,
                             owner=owner)
    ok = result.get("failed", 0) == 0
    record_outcome(
        "sync_many", ok,
        detail=f"synced={result.get('synced')} "
               f"failed={result.get('failed')}",
        latency_ms=(time.perf_counter() - started) * 1000)
    return result


def open_many(engine: Any, store: Any,
              tickets: Iterable[dict[str, Any]], *,
              workers: int | None = None,
              owner: bool = False) -> list[dict[str, Any]]:
    """File many tickets in parallel; per-origin-chat FIFO.

    Each ticket dict is ``RelayEngine.open_ticket`` kwargs.  A
    refused create leaves its ``failed`` link and a named result —
    never a fabricated issue, never a sunk batch.
    """
    seq = list(tickets)
    started = time.perf_counter()
    results = parallel_map(
        lambda t: engine.open_ticket(store, **t), seq,
        workers=workers, owner=owner, capture_errors=True,
        key=lambda t: f"chat:{t.get('origin_chat') or t.get('ref') or ''}")
    ok, detail = _batch_verdict(results)
    record_outcome("open_many", ok, detail=detail,
                   latency_ms=(time.perf_counter() - started) * 1000)
    return results


def post_many(engine: Any, store: Any,
              comments: Iterable[dict[str, Any]], *,
              workers: int | None = None,
              owner: bool = False) -> list[dict[str, Any]]:
    """Post many comments; per-ticket FIFO, tickets in parallel."""
    seq = list(comments)
    started = time.perf_counter()
    results = parallel_map(
        lambda c: engine.post_comment(store, c["ref"],
                                      author=c.get("author", ""),
                                      text=c.get("text", "")),
        seq, workers=workers, owner=owner, capture_errors=True,
        key=lambda c: f"ticket:{c.get('ref')}")
    ok, detail = _batch_verdict(results)
    record_outcome("post_many", ok, detail=detail,
                   latency_ms=(time.perf_counter() - started) * 1000)
    return results


def close_many(engine: Any, store: Any, refs: Iterable[str], *,
               by: str = "", workers: int | None = None,
               owner: bool = False) -> list[dict[str, Any]]:
    """Close many tickets in parallel; per-ticket FIFO."""
    seq = list(refs)
    started = time.perf_counter()
    results = parallel_map(
        lambda ref: engine.close_ticket(store, ref, by=by), seq,
        workers=workers, owner=owner, capture_errors=True,
        key=lambda ref: f"ticket:{ref}")
    ok, detail = _batch_verdict(results)
    record_outcome("close_many", ok, detail=detail,
                   latency_ms=(time.perf_counter() - started) * 1000)
    return results


def deliver_pending_many(engine: Any, store: Any, *,
                         workers: int | None = None,
                         owner: bool = False) -> dict[str, Any]:
    """Flush queued pending posts: per-chat FIFO, chats parallel."""
    started = time.perf_counter()
    links = [link for link in store.list_all() if link.pending_posts]
    results = parallel_map(
        lambda link: engine.deliver_pending(store, link.ref), links,
        workers=workers, owner=owner, capture_errors=True,
        key=lambda link: f"chat:{link.origin_chat or link.ref}")
    delivered = sum(int(r.get("delivered", 0) or 0) for r in results
                    if isinstance(r, dict))
    remaining = sum(int(r.get("remaining", 0) or 0) for r in results
                    if isinstance(r, dict))
    ok = remaining == 0 and all(
        r.get("ok") for r in results if isinstance(r, dict))
    record_outcome("deliver_pending_many", ok,
                   detail=f"delivered={delivered} remaining={remaining}",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": ok, "tickets": len(links), "delivered": delivered,
            "remaining": remaining, "results": results}


def refile_failed(engine: Any, store: Any, *,
                  workers: int | None = None,
                  owner: bool = False) -> list[dict[str, Any]]:
    """Re-file every ``failed`` ticket under a fresh ref, in parallel.

    Explicit recovery: the failed link stays on record (audit), the
    new filing is a new ticket — never a silent duplicate of a
    live issue, because a failed link by definition has none.
    """
    failed = store.list_all(state="failed")
    tickets = [{"repo": link.repo, "title": link.title,
                "reporter": link.reporter,
                "reporter_id": link.reporter_id,
                "origin_platform": link.origin_platform,
                "origin_chat": link.origin_chat,
                "origin_thread": link.origin_thread}
               for link in failed]
    if not tickets:
        record_outcome("refile_failed", True, detail="none failed")
        return []
    results = open_many(engine, store, tickets, workers=workers,
                        owner=owner)
    for link, result in zip(failed, results):
        if isinstance(result, dict):
            result["refiled_from"] = link.ref
    return results


# ---------------------------------------------------------------------------
# Audit / health
# ---------------------------------------------------------------------------

def board_stats(store: Any) -> dict[str, Any]:
    """Ticket board counts by state/repo/chat + pending/failures."""
    links = store.list_all()
    by_state: dict[str, int] = {}
    by_repo: dict[str, int] = {}
    by_chat: dict[str, int] = {}
    for link in links:
        by_state[link.state] = by_state.get(link.state, 0) + 1
        by_repo[link.repo] = by_repo.get(link.repo, 0) + 1
        if link.origin_chat:
            by_chat[link.origin_chat] = \
                by_chat.get(link.origin_chat, 0) + 1
    return {"tickets": len(links), "by_state": by_state,
            "by_repo": by_repo, "chats": len(by_chat),
            "pending_posts": sum(len(l.pending_posts) for l in links),
            "failures": sum(len(l.failures) for l in links),
            "open": by_state.get("open", 0)}


def audit_store(store: Any, *, stale_after_s: float = 7200.0,
                now: float | None = None) -> dict[str, Any]:
    """Store audit: duplicates, orphans, pending, stale syncs.

    Read-only supervision: names every anomaly, repairs nothing
    silently.  ``stale_after_s=0`` means never stale (owner call).
    """
    links = store.list_all()
    now = time.time() if now is None else now
    refs: dict[str, int] = {}
    issues: dict[str, int] = {}
    for link in links:
        refs[link.ref] = refs.get(link.ref, 0) + 1
        if link.issue_number:
            key = f"{link.repo}#{link.issue_number}"
            issues[key] = issues.get(key, 0) + 1
    stale = [link.ref for link in links
             if link.state == "open" and stale_after_s > 0
             and (link.last_synced_at is None
                  or now - link.last_synced_at > stale_after_s)]
    audit = {
        "tickets": len(links),
        "duplicate_refs": sorted(r for r, n in refs.items() if n > 1),
        "duplicate_issues": sorted(k for k, n in issues.items()
                                   if n > 1),
        "failed": [l.ref for l in links if l.state == "failed"],
        "open_without_issue": [l.ref for l in links
                               if l.state == "open"
                               and not l.issue_number],
        "pending_posts": {l.ref: len(l.pending_posts) for l in links
                          if l.pending_posts},
        "stale_open": stale,
        "degraded": store.degraded_reason()
        if hasattr(store, "degraded_reason") else "",
    }
    audit["ok"] = not (audit["duplicate_refs"]
                       or audit["duplicate_issues"]
                       or audit["open_without_issue"]
                       or audit["degraded"])
    return audit


def health(store: Any = None) -> dict[str, Any]:
    """Department status: store, board, audit, lanes, learning."""
    from .config import RelayConfig
    from .store import TicketRelayStore, ticket_relay_path

    if store is None:
        store = TicketRelayStore(ticket_relay_path())
    audit = audit_store(store)
    return {
        "ok": audit["ok"], "department": DEPARTMENT,
        "schema": DEPARTMENT_SCHEMA,
        "store": str(getattr(store, "path", "")),
        "store_schema": getattr(store, "schema", None),
        "board": board_stats(store), "audit": audit,
        "config": RelayConfig.from_env().to_dict(),
        "specialists": sorted(SPECIALISTS),
        "lanes": lane_stats(), "workers_env": WORKERS_ENV,
        "metrics": metrics(), "learning": learning_stats(),
    }


# ---------------------------------------------------------------------------
# QA / standalone proof (fake GitHub seam, no network/credentials)
# ---------------------------------------------------------------------------

class _FakeGitHub:
    """In-memory GitHub seam with optional per-call latency (IO)."""

    def __init__(self, latency_s: float = 0.0,
                 fail_repos: Iterable[str] = ()) -> None:
        self.latency_s = latency_s
        self.fail_repos = set(fail_repos)
        self._lock = threading.Lock()
        self._next = 0
        self.issues: dict[tuple[str, int], dict[str, Any]] = {}
        self.comments: dict[tuple[str, int], list[dict[str, Any]]] = {}

    def _wait(self, repo: str) -> None:
        if self.latency_s:
            time.sleep(self.latency_s)
        if repo in self.fail_repos:
            raise RuntimeError(f"github refused {repo}")

    def create_issue(self, repo, title, body="", labels=None):
        self._wait(repo)
        with self._lock:
            self._next += 1
            number = self._next
            self.issues[(repo, number)] = {
                "number": number, "state": "open", "comments": 0,
                "url": f"https://example.invalid/{repo}/{number}",
                "title": title, "body": body}
            self.comments[(repo, number)] = []
            return dict(self.issues[(repo, number)])

    def comment_issue(self, repo, number, body):
        self._wait(repo)
        with self._lock:
            cid = len(self.comments[(repo, number)]) + 1
            self.comments[(repo, number)].append(
                {"id": cid, "body": body, "user": {"login": "devon"}})
            return {"id": cid}

    def get_issue(self, repo, number):
        self._wait(repo)
        return dict(self.issues[(repo, number)])

    def list_issue_comments(self, repo, number):
        self._wait(repo)
        return list(self.comments[(repo, number)])

    def close_issue(self, repo, number):
        self._wait(repo)
        self.issues[(repo, number)]["state"] = "closed"
        return dict(self.issues[(repo, number)])

    def add_human_comment(self, repo, number, body, author="human"):
        with self._lock:
            cid = len(self.comments[(repo, number)]) + 1000
            self.comments[(repo, number)].append(
                {"id": cid, "body": body, "user": {"login": author}})


def _demo_engine(store_path: Any, *, tickets: int = 24,
                 latency_s: float = 0.03, fail: bool = False):
    """Fake-backed engine + store seeded with open tickets."""
    from .relay import RelayEngine
    from .store import TicketRelayStore

    sent: list[tuple[str, str]] = []
    guard = threading.Lock()

    def send(chat: str, text: str) -> dict[str, Any]:
        with guard:
            sent.append((chat, text))
        return {"ok": True}

    github = _FakeGitHub(latency_s=latency_s,
                         fail_repos=("bad/repo",) if fail else ())
    engine = RelayEngine(github, send=send)
    store = TicketRelayStore(store_path)
    opened = open_many(engine, store, [
        {"repo": "owner/repo", "title": f"ticket {i}",
         "origin_chat": f"discord:chan-{i % 6}",
         "reporter": "owner"} for i in range(tickets)])
    for result in opened:
        github.add_human_comment("owner/repo",
                                 result["issue_number"],
                                 "looking into it")
    return engine, store, github, sent, opened


def qa_self_check() -> dict[str, Any]:
    """QA department: loop, exactly-once, isolation, recovery, lanes."""
    import tempfile
    from pathlib import Path

    from .relay import RelayEngine
    from .store import TicketLink, TicketRelayStore

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    with tempfile.TemporaryDirectory(prefix="nm-relay-qa-") as td:
        root = Path(td)
        engine, store, github, sent, opened = _demo_engine(
            root / "tickets.json", tickets=12, latency_s=0.0)
        check("open-many-files-all",
              all(r.get("ok") for r in opened)
              and board_stats(store)["open"] == 12)
        synced = sync_many(engine, store)
        check("sync-many-posts-comments",
              synced["synced"] == 12 and synced["posted"] == 12)
        again = sync_many(engine, store)
        check("sync-exactly-once", again["posted"] == 0)
        # Dead ticket isolation: one repo refuses, the rest sync.
        bad_store = TicketRelayStore(root / "bad.json")
        bad_engine = RelayEngine(_FakeGitHub(fail_repos=("bad/repo",)),
                                 send=lambda c, t: {"ok": True})
        bad_store.add(TicketLink(ref="T-bad", repo="bad/repo",
                                 issue_number=1, state="open",
                                 origin_chat="discord:x"))
        good = bad_engine.open_ticket(bad_store, repo="owner/repo",
                                      title="good",
                                      origin_chat="discord:y")
        mixed = sync_many(bad_engine, bad_store)
        check("dead-ticket-isolated",
              mixed["synced"] == 1 and mixed["failed"] == 1
              and good.get("ok"))
        # Failed create -> failed link -> explicit refile recovers.
        fail_store = TicketRelayStore(root / "fail.json")
        fail_engine = RelayEngine(
            _FakeGitHub(fail_repos=("owner/repo",)),
            send=lambda c, t: {"ok": True})
        refused = fail_engine.open_ticket(
            fail_store, repo="owner/repo", title="nope",
            origin_chat="discord:z")
        check("refused-create-is-failed-link",
              refused.get("ok") is False
              and board_stats(fail_store)["by_state"].get("failed") == 1)
        fail_engine.github = _FakeGitHub()
        refiled = refile_failed(fail_engine, fail_store)
        check("refile-failed-recovers",
              len(refiled) == 1 and refiled[0].get("ok")
              and board_stats(fail_store)["open"] == 1)
        # Pending posts: no sender queues, sender later flushes FIFO.
        pend_store = TicketRelayStore(root / "pend.json")
        no_send = RelayEngine(_FakeGitHub(), send=None)
        opened_p = no_send.open_ticket(pend_store, repo="owner/repo",
                                       title="p",
                                       origin_chat="discord:p")
        no_send.github.add_human_comment(
            "owner/repo", opened_p["issue_number"], "hi")
        no_send.sync_ticket(pend_store, opened_p["ref"])
        check("pending-queued-without-sender",
              board_stats(pend_store)["pending_posts"] >= 1)
        delivered: list[str] = []
        no_send.send = lambda c, t: delivered.append(t) or {"ok": True}
        flushed = deliver_pending_many(no_send, pend_store)
        check("pending-flush-delivers",
              flushed["ok"] and flushed["remaining"] == 0
              and len(delivered) >= 1)
        # Corrupt store: quarantine + named degradation, never silent.
        corrupt = root / "corrupt.json"
        corrupt.write_text("{nope", encoding="utf-8")
        cstore = TicketRelayStore(corrupt)
        check("corrupt-store-quarantined",
              cstore.list_all() == [] and bool(cstore.degraded_reason())
              and bool(list(root.glob("corrupt.json.corrupt-*"))))
        # Legacy bare-list store migrates.
        legacy = root / "legacy.json"
        legacy.write_text(json.dumps(
            [TicketLink(ref="T-old", repo="owner/repo",
                        issue_number=7, state="open").to_dict()]),
            encoding="utf-8")
        lstore = TicketRelayStore(legacy)
        check("legacy-store-migrates",
              lstore.get("T-old") is not None
              and lstore.find_by_issue("owner/repo", 7) is not None)
        check("audit-clean", audit_store(store)["ok"])
        check("per-key-fifo", _per_key_fifo_proof()["ok"])
        check("owner-lane-under-saturation",
              _owner_under_saturation()["ok"])
        closed = close_many(engine, store,
                            [r["ref"] for r in opened[:3]])
        check("close-many", all(r.get("ok") for r in closed))
    ok = all(c["ok"] for c in checks)
    record_outcome("qa_self_check", ok,
                   detail=f"{sum(c['ok'] for c in checks)}/{len(checks)}")
    return {"ok": ok, "department": DEPARTMENT, "checks": checks}


def self_proof(*, tickets: int = 24, latency_s: float = 0.05,
               ) -> dict[str, Any]:
    """Standalone proof: serial vs parallel sync, owner lane, QA.

    Each ticket sync is two GitHub calls at ``latency_s`` (IO).
    Serial = one lane; parallel = per-ticket/per-chat lanes.  Same
    tickets, same posts — only architecture differs.
    """
    import tempfile
    from pathlib import Path

    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="nm-relay-proof-") as td:
        root = Path(td)

        def run(label: str, workers: int | None) -> dict[str, Any]:
            with suppress_learning():
                engine, store, _gh, sent, _opened = _demo_engine(
                    root / f"{label}.json", tickets=tickets,
                    latency_s=latency_s)
                t0 = time.perf_counter()
                result = sync_many(engine, store, workers=workers)
                elapsed = time.perf_counter() - t0
            return {"elapsed_s": round(elapsed, 4),
                    "synced": result["synced"],
                    "failed": result["failed"],
                    "posted": result["posted"],
                    "ok": result["synced"] == tickets
                    and result["posted"] == tickets}

        serial = run("serial", workers=1)
        parallel = run("parallel", workers=min(tickets, 16))
        owner = _owner_under_saturation()
        fifo = _per_key_fifo_proof()
        qa = qa_self_check()
        speedup = (serial["elapsed_s"] / parallel["elapsed_s"]
                   if parallel["elapsed_s"] else 0.0)
        ok = bool(serial["ok"] and parallel["ok"] and owner["ok"]
                  and fifo["ok"] and qa["ok"] and speedup > 2.0)
        proof = {
            "ok": ok, "department": DEPARTMENT,
            "schema": DEPARTMENT_SCHEMA, "tickets": tickets,
            "latency_s": latency_s, "parallel_workers": min(tickets, 16),
            "serial": serial,
            "parallel": parallel, "speedup": round(speedup, 2),
            "owner_under_saturation": owner, "per_key_fifo": fifo,
            "qa": qa,
            "elapsed_s": round(time.perf_counter() - started, 4),
        }
    record_outcome("standalone_proof", proof["ok"],
                   detail=f"speedup={proof['speedup']}x",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return proof


def tool_spec() -> dict[str, Any]:
    """Registry tool spec for the coordinator to wire (no registry edit here)."""
    return {
        "name": "relay_department",
        "module": "nomorals.relay.department",
        "description": "Relay corporation: parallel ticket sync/open/"
                       "comment/close lanes, pending delivery, "
                       "refile, store audit, health/QA/learning.",
        "actions": {
            "health": {"args": {}},
            "sync_many": {"args": {"refs": "list?", "owner": "bool?"}},
            "open_many": {"args": {"tickets": "list"}},
            "post_many": {"args": {"comments": "list"}},
            "close_many": {"args": {"refs": "list"}},
            "deliver_pending": {"args": {}},
            "refile_failed": {"args": {}},
            "audit": {"args": {}},
            "qa": {"args": {}}, "proof": {"args": {}},
            "learning": {"args": {}},
        },
        "standalone": "python -m nomorals.relay "
                      "[demo|doctor|health|json|tool-spec]",
        "workers_env": WORKERS_ENV,
    }



def main(argv: Optional[Sequence[str]] = None) -> int:
    """Standalone CLI: demo | doctor | health | json | tool-spec.

    ``python -m nomorals.relay demo`` runs the full
    self-proof (serial-vs-parallel timing, owner lane under
    saturation, per-key FIFO, QA) in isolated temp state — no live
    system, credentials or network — and exits 0 only if every
    check passes.  ``doctor`` is QA + health; ``health``/``json``
    print the status surface; ``tool-spec`` prints the registry
    tool spec the coordinator wires.
    """
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.relay",
        description="The relay department, standalone.")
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
    except Exception as exc:  # noqa: BLE001 — honest failure surface
        record_outcome("standalone_proof", False, status="errored",
                       detail=f"errored: {type(exc).__name__}")
        print(json.dumps({"ok": False,
                          "error": f"{type(exc).__name__}: {exc}"},
                         indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
