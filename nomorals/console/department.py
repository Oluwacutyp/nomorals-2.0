"""The console department as a complete corporation.

The specialists (palette / themes / dashboard / commands /
discovery / godconsole / cockpit / alerts / widgets) already
cover the domain: the terminal surface of the whole system.
This organ is the corporation around them — every department a
Hollywood/Google/Apple-grade operation has around its specialists,
composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  responsibility, declared in one place (:data:`SPECIALISTS`).
- **Pipeline lanes, serial queue killed** — a typed command no
  longer runs synchronously on the UI thread, freezing frame,
  input and events behind the slowest command: the GodConsole
  dispatches commands to reserved owner-interactive
  ``PriorityLaneExecutor`` lanes (bounded grace for instant
  commands, slow ones finish in background and land in the
  output pane), the event buffer is bounded with owner events
  never dropped, and panels/views/commands/search batch in
  parallel with per-session FIFO, aging and backpressure.
  Lane width is profile-aware (runtime tune) with an unlimited
  owner override (``NM_CONSOLE_WORKERS``, ``0`` = sized to the
  work); capability never shrinks with the profile — a small
  terminal gets the same console, narrower lanes.
- **State** — command history, session recording, discovery
  usage and the failure ledger are the durable stores; health
  reports them honestly.
- **Metrics / health / audit** — per-action counters/latencies,
  event-buffer stats (pushed/dropped/retained), theme validation
  and a health surface (commands, views, lanes, learning).
- **Recovery / supervision** — a crashing command or panel is
  isolated to its slot, views degrade to a named placeholder,
  retry with backoff, fail-open learning.
- **Learning / evolution** — every outcome, success AND failure,
  records into ``core.department_learning.record_outcome`` under
  its true label.  ``learning_stats`` consumes the shared ledger.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.console`` (demo/doctor/health/
  json/tool-spec) prove the department alone, including
  serial-vs-parallel panel timing, slow-command UI latency and
  the owner lane under saturation.  No terminal takeover, no
  network, no credentials.

Owner sovereignty: palette/theme/width/grace/lanes are all
owner-tunable without limit; nothing here gates a command.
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
    "complete_many", "event_stats", "health", "lane_stats",
    "learned", "learning_stats", "main", "make_lanes", "metrics",
    "parallel_map", "qa_self_check", "record_outcome",
    "render_panels", "render_views_many", "resolve_workers",
    "run_commands_many", "search_many", "self_proof",
    "suppress_learning", "tool_spec", "with_retry",
]

DEPARTMENT = "console"
DEPARTMENT_SCHEMA = "nomorals.console.department/v1"
WORKERS_ENV = "NM_CONSOLE_WORKERS"
_log = logging.getLogger(__name__)

SPECIALISTS: dict[str, dict[str, str]] = {
    "palette": {"module": "nomorals.console.palette",
                "responsibility": "colour/ANSI primitives, visible-width truncation, owner palette law"},
    "themes": {"module": "nomorals.console.themes",
               "responsibility": "theme registry, role validation, previews"},
    "dashboard": {"module": "nomorals.console.dashboard",
                  "responsibility": "status/games/jobs/brain/debug/adapters/health/top views over one snapshot"},
    "commands": {"module": "nomorals.console.commands",
                 "responsibility": "console command dispatch, completion, highlighting, history"},
    "discovery": {"module": "nomorals.console.discovery",
                  "responsibility": "command registry, fuzzy search, completion, usage learning"},
    "godconsole": {"module": "nomorals.console.godconsole",
                   "responsibility": "fullscreen TUI: input line, bounded priority event buffer, non-blocking command lanes"},
    "cockpit": {"module": "nomorals.console.cockpit",
                "responsibility": "missions/organs/browser/ledger/budget cockpit over injected providers"},
    "alerts-cost-debug": {"module": "nomorals.console.alerts",
                          "responsibility": "alert policy, cost meter, debug hub, failure ledger, session recording"},
    "widgets": {"module": "nomorals.console.widgets",
                "responsibility": "charts, gauges, tables, watch screens, message feed"},
    "transcript": {"module": "nomorals.console.transcript",
                "responsibility": "session transcript export (markdown/json/plain), plain-text accessible rendering, replay audit"},
    "tools": {"module": "nomorals.console.tools",
                "responsibility": "registry tool + CLI surface: views/commands/search/transcript dispatch, true-label learning"},
    "pipeline": {"module": "nomorals.console.department",
                 "responsibility": "parallel panel/command/search lanes, per-session FIFO, owner lane, backpressure"},
    "parity-query": {"module": "nomorals.console.query",
                "responsibility": "one validated parity surface: catalog/scoped reads + writes, endpoint/CLI/brain/plain-words delegation"},
    "corporation": {"module": "nomorals.console.department",
                    "responsibility": "metrics, health/status, audit, recovery supervision, learning/evolution, QA, standalone proof, docs"},
}

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "console_learning_suppressed", default=0)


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
    """Record one console outcome: local metrics + shared learning.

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
        _log.debug("console learning record unavailable: %s", exc)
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
    """Lane width for parallel console work.

    Precedence: explicit ``workers`` > ``NM_CONSOLE_WORKERS``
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
        thread_name_prefix="console-lane", work_kind="unknown")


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
# Batch pipeline: panels / views / commands / search, per-session FIFO
# ---------------------------------------------------------------------------

def render_panels(providers: dict[str, Callable[[], Any]], *,
                  workers: int | None = None,
                  owner: bool = False) -> dict[str, Any]:
    """Fetch/render many panels in parallel; one slow panel starves none.

    Each provider is a snapshot/render callable (IO-bound in the
    live system: adapters, scheduler, brain, jobs).  Serial panel
    fetching was the dashboard's queue; here every panel rides its
    own lane and a crashing panel degrades to a named placeholder
    in its own slot — the frame always renders.
    """
    started = time.perf_counter()
    items = list(providers.items())

    def one(item: tuple[str, Callable[[], Any]]) -> tuple[str, Any]:
        name, fn = item
        try:
            return name, fn()
        except Exception as exc:  # noqa: BLE001 — panel isolation
            return name, {"ok": False, "panel": name,
                          "error": f"{type(exc).__name__}: {exc}",
                          "placeholder": f"{name} unavailable"}

    results = parallel_map(one, items, workers=workers, owner=owner,
                           capture_errors=True,
                           key=lambda it: f"panel:{it[0]}")
    panels = dict(r for r in results if isinstance(r, tuple))
    failed = [n for n, v in panels.items()
              if isinstance(v, dict) and v.get("ok") is False]
    record_outcome("render_panels", not failed,
                   detail=f"failed={failed}" if failed else "",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return panels


def render_views_many(snapshot: dict[str, Any] | None,
                      views: Iterable[str], *,
                      workers: int | None = None,
                      owner: bool = False,
                      color: bool | None = False,
                      ) -> dict[str, str]:
    """Render many dashboard views over one snapshot, in parallel."""
    from .dashboard import render_view

    seq = list(views)
    started = time.perf_counter()
    results = parallel_map(
        lambda v: (v, render_view(snapshot, v, bare=True,
                                  color=color)),
        seq, workers=workers, owner=owner, capture_errors=True,
        key=lambda v: f"view:{v}")
    out = {v: text for v, text in results if isinstance(text, str)}
    record_outcome("render_views_many", len(out) == len(seq),
                   detail=f"{len(out)}/{len(seq)} views",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return out


def run_commands_many(handler: Callable[[str], Any],
                      commands: Iterable[str], *,
                      workers: int | None = None,
                      owner: bool = True,
                      session: str = "console",
                      ) -> list[dict[str, Any]]:
    """Run many console commands on owner lanes, results in order.

    Commands for one session keep FIFO submission order per
    session key when ``workers=1`` semantics are asked for; by
    default each command is its own key so a slow command never
    blocks a fast one behind it (the GodConsole posture), and the
    owner lane is reserved.  A crashing command is isolated.
    """
    seq = list(commands)
    started = time.perf_counter()

    def one(item: tuple[int, str]) -> dict[str, Any]:
        idx, cmd = item
        t0 = time.perf_counter()
        try:
            return {"ok": True, "index": idx, "command": cmd,
                    "output": handler(cmd),
                    "latency_ms": round(
                        (time.perf_counter() - t0) * 1000, 3)}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "index": idx, "command": cmd,
                    "error": f"{type(exc).__name__}: {exc}",
                    "latency_ms": round(
                        (time.perf_counter() - t0) * 1000, 3)}

    results = parallel_map(
        one, list(enumerate(seq)), workers=workers, owner=owner,
        capture_errors=True,
        key=lambda it: f"{session}:{it[0]}")
    ok, detail = _batch_verdict(results)
    record_outcome("run_commands_many", ok, detail=detail,
                   latency_ms=(time.perf_counter() - started) * 1000)
    return results


def search_many(registry: Any, queries: Iterable[str], *,
                limit: int = 8, workers: int | None = None,
                owner: bool = False) -> dict[str, list[str]]:
    """Fuzzy command search for many queries in parallel."""
    seq = list(queries)
    results = parallel_map(
        lambda q: (q, registry.search(q, limit=limit)), seq,
        workers=workers, owner=owner, capture_errors=True)
    return {q: hits for q, hits in results
            if isinstance(hits, list)}


def complete_many(prefixes: Iterable[str], *,
                  workers: int | None = None,
                  owner: bool = False) -> dict[str, list[str]]:
    """Tab-completion candidates for many prefixes in parallel."""
    from .commands import complete

    seq = list(prefixes)
    results = parallel_map(lambda p: (p, complete(p)), seq,
                           workers=workers, owner=owner,
                           capture_errors=True)
    return {p: hits for p, hits in results if isinstance(hits, list)}


def event_stats(buffer: Any = None) -> dict[str, Any]:
    """Event-buffer posture: bounded, owner events never dropped."""
    if buffer is None:
        from .godconsole import EventBuffer

        buffer = EventBuffer()
    return buffer.stats()


# ---------------------------------------------------------------------------
# Health / QA / standalone proof
# ---------------------------------------------------------------------------

def health(snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
    """Department status: commands, views, themes, lanes, learning."""
    from .commands import ConsoleCommands
    from .discovery import CommandRegistry
    from .themes import assert_no_banned_codes, list_themes, theme_name

    registry = CommandRegistry()
    loaded = registry.load_from_console()
    themes = list_themes()
    invalid = assert_no_banned_codes()
    views = render_views_many(snapshot or {},
                              ["status", "games", "jobs", "brain",
                               "adapters", "health", "top", "debug"])
    return {
        "ok": not invalid and len(views) == 8,
        "department": DEPARTMENT, "schema": DEPARTMENT_SCHEMA,
        "commands": loaded, "registry_size": len(registry),
        "views": sorted(views),
        "view_chars": {k: len(v) for k, v in views.items()},
        "themes": themes, "theme": theme_name(),
        "invalid_themes": invalid,
        "events": event_stats(),
        "specialists": sorted(SPECIALISTS),
        "lanes": lane_stats(), "workers_env": WORKERS_ENV,
        "metrics": metrics(), "learning": learning_stats(),
        "_handler": ConsoleCommands.__name__,
    }


def qa_self_check() -> dict[str, Any]:
    """QA department: views, non-blocking commands, events, search."""
    from .commands import ConsoleCommands, complete
    from .discovery import CommandRegistry
    from .godconsole import EventBuffer, GodConsole
    from .themes import assert_no_banned_codes, list_themes

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    views = render_views_many({}, ["status", "jobs", "health"])
    check("views-render", len(views) == 3
          and all(isinstance(v, str) and v for v in views.values()))
    check("themes-valid",
          not assert_no_banned_codes() and bool(list_themes()))
    registry = CommandRegistry()
    registry.load_from_console()
    hits = search_many(registry, ["dash", "hist", "them"])
    check("search-many", all(hits[q] for q in hits))
    check("complete-many",
          bool(complete_many(["da", "hi"])["da"]) and bool(complete("da")))
    handler = ConsoleCommands(lambda: {})
    results = run_commands_many(handler.handle,
                                ["status", "help", "uptime"])
    check("commands-many-ordered",
          [r["command"] for r in results]
          == ["status", "help", "uptime"]
          and all(r["ok"] for r in results))
    # Slow command must not freeze the UI thread / next command.
    def slow_or_fast(cmd: str) -> str:
        if cmd == "slow":
            time.sleep(0.4)
        return f"out:{cmd}"

    gc = GodConsole(snapshot=lambda: {}, on_command=slow_or_fast,
                    command_grace_s=0.02)
    try:
        t0 = time.perf_counter()
        for ch in "slow":
            gc._handle_key(ch)
        gc._handle_key("\r")
        submit_s = time.perf_counter() - t0
        for ch in "fast":
            gc._handle_key(ch)
        gc._handle_key("\r")
        gc.wait_idle(timeout=2.0)
        out = "\n".join(gc._output_lines)
        check("slow-command-never-blocks-ui",
              submit_s < 0.2 and "out:slow" in out
              and "out:fast" in out,
              f"submit_s={submit_s:.3f}")
        check("command-lanes-stats", gc.command_stats()["completed"] >= 2)
    finally:
        gc.close()
    # Event buffer: bounded, owner events survive a flood.
    buf = EventBuffer(max_events=10, max_pending=50)
    for i in range(500):
        buf.push(f"bg-{i}")
    buf.push("owner-alert", owner=True)
    drained = buf.drain()
    stats = buf.stats()
    check("event-buffer-bounded-owner-kept",
          stats["dropped"] > 0 and "owner-alert" in drained
          and len(drained) <= 20)
    # Crashing panel isolated to its placeholder.
    panels = render_panels({
        "good": lambda: "fine",
        "bad": lambda: (_ for _ in ()).throw(RuntimeError("boom")),
    })
    check("panel-crash-isolated",
          panels["good"] == "fine"
          and panels["bad"].get("placeholder") == "bad unavailable")
    check("per-key-fifo", _per_key_fifo_proof()["ok"])
    check("owner-lane-under-saturation",
          _owner_under_saturation()["ok"])
    ok = all(c["ok"] for c in checks)
    record_outcome("qa_self_check", ok,
                   detail=f"{sum(c['ok'] for c in checks)}/{len(checks)}")
    return {"ok": ok, "department": DEPARTMENT, "checks": checks}


def self_proof(*, panels: int = 24, panel_s: float = 0.05,
               ) -> dict[str, Any]:
    """Standalone proof: serial vs parallel panels, UI latency, QA.

    Panel providers sleep ``panel_s`` (snapshot IO).  Serial = one
    lane; parallel = a lane per panel.  Plus the slow-command UI
    submit latency vs the old synchronous posture, owner lane
    under saturation, per-key FIFO and QA.
    """
    from .godconsole import GodConsole

    started = time.perf_counter()
    providers = {f"panel-{i}": (lambda i=i: (
        time.sleep(panel_s), f"panel-{i}-data")[1])
        for i in range(panels)}

    def run(workers: int | None) -> dict[str, Any]:
        items = list(providers.items())
        t0 = time.perf_counter()
        results = parallel_map(lambda it: (it[0], it[1]()), items,
                               workers=workers, capture_errors=True)
        elapsed = time.perf_counter() - t0
        return {"elapsed_s": round(elapsed, 4),
                "panels": len([r for r in results
                               if isinstance(r, tuple)]),
                "ok": len(results) == panels}

    with suppress_learning():
        serial = run(workers=1)
        parallel = run(workers=min(panels, 16))
    # UI submit latency with a slow command (old posture: 0.4 s).
    gc = GodConsole(snapshot=lambda: {},
                    on_command=lambda c: (time.sleep(0.4),
                                          f"out:{c}")[1],
                    command_grace_s=0.02)
    try:
        t0 = time.perf_counter()
        for ch in "slow":
            gc._handle_key(ch)
        gc._handle_key("\r")
        submit_s = time.perf_counter() - t0
        gc.wait_idle(timeout=2.0)
        ui = {"submit_s": round(submit_s, 4),
              "synchronous_would_be_s": 0.4,
              "output_landed": any("out:slow" in ln
                                   for ln in gc._output_lines),
              "ok": submit_s < 0.2}
    finally:
        gc.close()
    owner = _owner_under_saturation()
    fifo = _per_key_fifo_proof()
    qa = qa_self_check()
    speedup = (serial["elapsed_s"] / parallel["elapsed_s"]
               if parallel["elapsed_s"] else 0.0)
    ok = bool(serial["ok"] and parallel["ok"] and ui["ok"]
              and ui["output_landed"] and owner["ok"] and fifo["ok"]
              and qa["ok"] and speedup > 2.0)
    proof = {
        "ok": ok, "department": DEPARTMENT,
        "schema": DEPARTMENT_SCHEMA, "panels": panels,
        "panel_s": panel_s, "parallel_workers": min(panels, 16),
        "serial": serial, "parallel": parallel,
        "speedup": round(speedup, 2), "ui_submit": ui,
        "owner_under_saturation": owner, "per_key_fifo": fifo,
        "qa": qa, "health": {k: v for k, v in health().items()
                             if k != "learning"},
        "elapsed_s": round(time.perf_counter() - started, 4),
    }
    record_outcome("standalone_proof", proof["ok"],
                   detail=f"speedup={proof['speedup']}x",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return proof


def tool_spec() -> dict[str, Any]:
    """Registry tool spec for the coordinator to wire (no registry edit here)."""
    return {
        "name": "console_department",
        "module": "nomorals.console.department",
        "description": "Console corporation: parallel panels/views/"
                       "commands/search lanes, bounded owner event "
                       "buffer, health/QA/learning.",
        "actions": {
            "health": {"args": {}},
            "render_views_many": {"args": {"views": "list"}},
            "run_commands_many": {"args": {"commands": "list"}},
            "search_many": {"args": {"queries": "list"}},
            "complete_many": {"args": {"prefixes": "list"}},
            "event_stats": {"args": {}},
            "qa": {"args": {}}, "proof": {"args": {}},
            "learning": {"args": {}},
        },
        "standalone": "python -m nomorals.console "
                      "[demo|doctor|health|json|tool-spec]",
        "workers_env": WORKERS_ENV,
    }



def main(argv: Sequence[str] | None = None) -> int:
    """Standalone CLI: demo | doctor | health | json | tool-spec.

    ``python -m nomorals.console demo`` runs the full
    self-proof (serial-vs-parallel timing, owner lane under
    saturation, per-key FIFO, QA) in isolated temp state — no live
    system, credentials or network — and exits 0 only if every
    check passes.  ``doctor`` is QA + health; ``health``/``json``
    print the status surface; ``tool-spec`` prints the registry
    tool spec the coordinator wires.
    """
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.console",
        description="The console department, standalone.")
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
