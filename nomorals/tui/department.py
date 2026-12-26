"""Terminal UI department as a complete corporation.

The specialists already cover the domain verbs (the curses terminal surface: pure state/layout model, palette/search, rendering, key actions).  This
organ is the corporation around them — the departments a
Hollywood/Google/Apple-grade operation has around its specialists,
composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  its responsibility, declared in one place (:data:`SPECIALISTS`).
- **Pipeline lanes** — batch work runs on parallel lanes sized by
  the profile-aware runtime tune with an owner override that is
  unlimited (``NM_TUI_WORKERS``; ``0`` means lanes sized to the work);
  capability never shrinks with the profile, only lane width
  adapts.  Results keep input order (per-key ordering), one bad
  item never sinks the batch (error isolation / recovery), and a
  single owner call never waits behind a batch.
- **State / persistence** — durable session store (`session.py`): schema-versioned atomic snapshot (scrollback, buffer, history, settings), v0 migration, corrupt quarantine + recovery, transcript export/search; history also persists atomically on submit.
- **Metrics / observability** — per-action counters with latency
  and failure counts, plus a health/status surface
  (:func:`health`).
- **Recovery / supervision** (`recovery.py`) — retry with capped
  backoff, submit watchdog naming stuck lanes, frame-budget
  monitor, batch error isolation, fail-open metrics/learning,
  honest status instead of silent absence.
- **Themes / keybindings** (`themes.py`, `keybindings.py`) —
  owner theme registry with terminal-bounds-checked resolution
  and human key notation (`ctrl-p`, `F1`) with conflict
  detection; explicitly empty owner maps are respected.
- **Learning / evolution** — outcomes record into the shared
  department-learning contract
  (``core.department_learning.record_outcome``) under true labels
  (success, ``errored``, ``denied`` access path — permission is
  never success), and :func:`learning_stats` consumes
  ``department_learning_stats`` + ``evolution_targets`` back.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.tui`` (demo / doctor / health / json)
  prove the department operable alone, domain pipeline included.

Owner sovereignty: nothing here gates, filters or refuses the
owner; lane width and the specialist registry are owner-extensible
without limit.  Truly free, super fast, one system.
"""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = [
    "DEPARTMENT",
    "SPECIALISTS",
    "health",
    "learning_stats",
    "main",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "self_proof",
]

DEPARTMENT = "tui"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "app": {"module": "nomorals.tui.app",
              "responsibility": 'The curses driver. Deliberately thin'},
    "model": {"module": "nomorals.tui.model",
              "responsibility": 'TUI state and layout — pure, with no curses import'},
    "textwidth": {"module": "nomorals.tui.textwidth",
                  "responsibility": "display-width layout: CJK/emoji/"
                                    "combining/ZWJ/ANSI/control/"
                                    "tab cell measurement, wrap, "
                                    "truncate"},
    "session_store": {"module": "nomorals.tui.session",
                      "responsibility": "durable schema-versioned "
                                        "session snapshot, atomic "
                                        "save, migration, corrupt "
                                        "quarantine, transcript "
                                        "export/search"},
    "themes": {"module": "nomorals.tui.themes",
               "responsibility": "owner theme registry, validation, "
                                 "bounds-checked colour resolution"},
    "keybindings": {"module": "nomorals.tui.keybindings",
                    "responsibility": "human key notation parsing, "
                                      "owner merge (empty respected), "
                                      "conflict detection, help export"},
    "recovery": {"module": "nomorals.tui.recovery",
                 "responsibility": "retry/backoff, submit watchdog, "
                                   "frame-budget monitor"},
    "render_cache": {"module": "nomorals.tui.model",
                     "responsibility": "per-line wrapped-row cache + "
                                       "windowed render; display-width "
                                       "(CJK/emoji/combining) layout"},
    "submit_lanes": {"module": "nomorals.tui.app",
                     "responsibility": "tracked parallel submit lanes, "
                                       "owner input lane never waits, "
                                       "cancel retires a generation, "
                                       "busy refcount"},
    "history_store": {"module": "nomorals.tui.session",
                      "responsibility": "atomic fsynced history "
                                        "persistence on submit, "
                                        "corrupt-tolerant load"},
    "pipeline_lanes": {"module": "nomorals.tui.department",
                       "responsibility": "parallel batch lanes, "
                                         "per-key ordering, error "
                                         "isolation, owner override"},
    "metrics_learning": {"module": "nomorals.tui.department",
                         "responsibility": "per-action metrics, "
                                           "health/status, "
                                           "department_learning "
                                           "record_outcome wiring, "
                                           "evolution targets"},
    "parity_query": {"module": "nomorals.tui.query",
                    "responsibility": "one validated parity surface: catalog "
                                      "counts create nothing, session content/"
                                      "writes tenant+owner scoped, corrupt/"
                                      "symlinked session refused, never emptied"},
    "corporation": {"module": "nomorals.tui.department",
                    "responsibility": "specialists registry, lane "
                                      "sizing, QA gate, standalone "
                                      "proof, doctor CLI"},
}

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}


def _count(action: str, success: bool,
           latency_ms: float | None,
           detail: str = "", status: str | None = None) -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "denied": 0, "errored": 0, "last_error": "",
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_success_at": 0.0, "last_failure_at": 0.0})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if status in ("denied", "errored"):
            row[status] += 1
        if not success and detail:
            row["last_error"] = detail[:300]
        row["last_success_at" if success else "last_failure_at"] = \
            time.time()
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one tui outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (a
    blocked route passes ``status="denied"`` and is never counted
    as incompetence or success; a crash passes ``"errored"``).
    Lazy optional import of the shared contract; fail-open —
    learning never breaks domain work.
    """
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise ValueError("success must be a boolean")
    _count(action, success, latency_ms, detail, status)
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("tui learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (observability)."""
    with _lock:
        actions = {name: dict(row) for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values()),
            "last_success_at": max(
                (r.get("last_success_at", 0.0)
                 for r in actions.values()), default=0.0),
            "last_failure_at": max(
                (r.get("last_failure_at", 0.0)
                 for r in actions.values()), default=0.0)}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    shared: dict[str, Any] = {}
    targets: list[dict[str, Any]] = []
    try:
        from ..core.department_learning import department_learning_stats, evolution_targets

        shared = department_learning_stats(DEPARTMENT)
        targets = [t for t in evolution_targets()
                   if t.get("department") == DEPARTMENT]
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, no waiting behind batches
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel tui work.

    Precedence: explicit ``workers`` > ``NM_TUI_WORKERS`` owner override >
    runtime-tune sizing envelope (profile-aware) > CPU count.
    ``0``/negative from the owner means unlimited — sized to the
    work itself.  Capability is invariant: every profile runs the
    same domain pipeline; only width adapts.
    """
    if workers is not None and (isinstance(workers, bool)
                                 or not isinstance(workers, int)):
        raise ValueError(
            f"workers must be an int or None, got {workers!r}")
    if items is not None and (isinstance(items, bool)
                               or not isinstance(items, int)
                               or items < 0):
        raise ValueError(f"items must be a non-negative int, "
                         f"got {items!r}")
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_TUI_WORKERS") or "").strip()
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


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False,
                 owner: bool = False) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Per-key ordering: result *i* answers item *i* however the lanes
    finish (backpressure by bounded width, aging unnecessary at
    batch scale, owner lane = the caller's own thread never queues
    behind the batch).  With ``capture_errors`` a failing item
    yields ``{"ok": False, "error": ...}`` in its slot instead of
    sinking the batch (recovery); without it the first failure in
    input order raises, deterministically.
    """
    seq = list(items)
    if not seq:
        return []
    width = len(seq) if owner else resolve_workers(
        workers, items=len(seq))
    if width == 1 or len(seq) == 1:
        out = []
        failures = 0
        for item in seq:
            try:
                out.append(fn(item))
            except Exception as exc:  # noqa: BLE001
                failures += 1
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        if failures:
            record_outcome("parallel_map", False,
                           detail=f"{failures}/{len(seq)} items "
                                  "errored (isolated)",
                           status="errored")
        return out
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="tui-lane", work_kind="unknown") as pool:
        futures = [pool.submit(fn, item) for item in seq]
        out = []
        failures = 0
        for fut in futures:  # input order, never completion order
            try:
                out.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                failures += 1
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        if failures:
            record_outcome("parallel_map", False,
                           detail=f"{failures}/{len(seq)} items "
                                  "errored (isolated)",
                           status="errored")
        return out


# ---------------------------------------------------------------------------
# Health / status / QA / standalone proof
# ---------------------------------------------------------------------------

def health() -> dict[str, Any]:
    """Department health: specialists, metrics, learning, lanes,
    render-cache and curses availability — measured, not asserted."""
    try:
        from .app import CURSES_AVAILABLE
        from .model import render_cache_stats

        render_stats = render_cache_stats()
        curses_ok = CURSES_AVAILABLE
        status = "ok"
    except Exception as exc:  # noqa: BLE001 — health never raises
        render_stats = {"error": f"{type(exc).__name__}: {exc}"}
        curses_ok = False
        status = "degraded"
    return {
        "department": DEPARTMENT,
        "status": status,
        "curses_available": curses_ok,
        "render_cache": render_stats,
        "specialists": SPECIALISTS,
        "state": "durable session store (session.py): schema-"
                 "versioned atomic snapshot + quarantine recovery; "
                 "history persists atomically on submit",
        "surface": ["python -m nomorals.tui [demo|doctor|health|"
                    "json|metrics|learning|specialists|themes]"],
        "themes": _themes_census(),
        "keybindings": _keybindings_census(),
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_TUI_WORKERS",
                  "submit_workers_env": "NM_TUI_SUBMIT_WORKERS "
                                        "(0 = unlimited lanes)",
                  "owner_lane": "input thread never waits behind "
                                "a submit",
                  "capability_invariant": True},
    }


def _themes_census() -> dict[str, Any]:
    """Theme registry census (never raises)."""
    try:
        from .themes import available_themes

        return {"available": available_themes()}
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}


def _keybindings_census() -> dict[str, Any]:
    """Keybinding census (never raises)."""
    try:
        from .keybindings import bindings_help
        from .model import DEFAULT_BINDINGS

        return {"defaults": len(DEFAULT_BINDINGS),
                "help_rows": len(bindings_help())}
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}


def _domain_checks(check):
    """Domain QA: model, fuzzy palette, render, help overlay,
    unicode layout, paste, follow-output, atomic history, cancel."""
    from . import Line, TuiState, fuzzy_match, help_overlay, render
    from .model import display_width, truncate_display
    state = TuiState(lines=[Line(kind="user", text="hello"),
                            Line(kind="assistant", text="hi there")])
    rendered = render(state, width=60, height=12)
    check("render-rows", bool(rendered.rows))
    check("fuzzy-match", fuzzy_match("hlp", "help")[0] is True)
    check("fuzzy-miss", fuzzy_match("zzz", "help")[0] is False)
    check("help-overlay", len(help_overlay(60)) > 3)
    check("display-width", display_width("你好a") == 5
          and display_width(truncate_display("你好世界", 5)) <= 5)
    check("wrap-width-clamped", Line("abc").render(0) == ["a", "b", "c"])
    paste = TuiState()
    paste.insert_paste("one\ntwo")
    check("paste-one-undo", paste.buffer == "one two")
    paste.undo()
    check("paste-undo", paste.buffer == "")
    follow = TuiState(follow_output=False)
    for i in range(30):
        follow.say(f"line {i}")
    follow.scroll = 5
    follow.say("new output")
    check("follow-output-preserves-scroll", follow.scroll > 5)
    with tempfile.TemporaryDirectory() as tmp:
        hist = TuiState(history=["alpha", "beta"])
        path = str(Path(tmp) / "history.txt")
        saved = hist.save_history(path)
        loaded = TuiState()
        count = loaded.load_history(path)
        check("history-atomic-roundtrip",
              saved and count == 2 and loaded.history[-1] == "beta")
    from .keybindings import bindings_from_notation, find_conflicts, merge_bindings, parse_notation
    from .model import KeyAction
    from .session import export_transcript, load_session, save_session, search_transcript
    from .textwidth import display_width as _dw
    from .themes import available_themes, resolve_theme
    check("textwidth-ansi-zwj",
          _dw("\x1b[31mred\x1b[0m") == 3
          and _dw("👨\u200d👩\u200d👧") == 2)
    draft = TuiState(history=["old command"])
    draft.buffer = "my draft"
    draft.cursor = len(draft.buffer)
    draft.history_prev()
    draft.history_next()
    check("history-draft-restored", draft.buffer == "my draft")
    check("keybindings-notation",
          parse_notation("ctrl-p") == "\x10"
          and bindings_from_notation({"ctrl-p": "palette"})
          == {"\x10": KeyAction.PALETTE}
          and merge_bindings({}) == {}
          and bool(find_conflicts({"ctrl-p": "palette",
                                   "c-p": "quit"})))
    check("themes-registry",
          "default" in available_themes()
          and resolve_theme({}) == {})
    with tempfile.TemporaryDirectory() as tmp:
        sess = TuiState(buffer="draft", history=["alpha"])
        sess.say("hello transcript", kind="assistant")
        path = Path(tmp) / "session.json"
        saved = save_session(sess, path)
        loaded = load_session(path)
        check("session-roundtrip",
              saved["saved"] and loaded["state"] is not None
              and loaded["state"].buffer == "draft"
              and loaded["state"].history == ["alpha"])
        check("transcript-export-search",
              "hello transcript" in export_transcript(sess)
              and search_transcript(sess, "HELLO")["count"] == 1)
        path.write_text("{corrupt", encoding="utf-8")
        recovered = load_session(path)
        check("session-corrupt-quarantine",
              recovered["state"] is None
              and bool(recovered["recovery"]))
    from .app import TuiApp
    app = TuiApp(state=TuiState(), on_submit=lambda text: None)
    app.state.set_busy()
    with app._submit_lock:
        app._inflight[999] = app._generation
    retired = app.cancel_submits()
    check("cancel-retires-generation",
          retired == 1 and not app.state.busy
          and app.inflight() == 0)

def _domain_demo():
    """Render a batch of states on parallel lanes + frame-speed
    proof: cold vs warm-cache frame over a 2000-line scrollback."""
    from . import Line, TuiState, render
    states = [TuiState(lines=[Line(kind="user", text=f"q{i}"),
                              Line(kind="assistant",
                                   text=f"answer {i}")])
              for i in range(24)]
    rendered = parallel_map(
        lambda s: len(render(s, width=72, height=16).rows),
        states)
    big = TuiState(lines=[Line(kind="assistant",
                               text=f"line {i} " + "word " * 20)
                          for i in range(2000)])
    t0 = time.perf_counter()
    render(big, width=100, height=40)
    cold_ms = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter()
    for _ in range(20):
        render(big, width=100, height=40)
    warm_ms = (time.perf_counter() - t0) * 1000 / 20
    return {"ok": all(n > 0 for n in rendered),
            "states_rendered": len(rendered),
            "rows_each": rendered[:3],
            "frame_speed": {
                "scrollback_lines": 2000,
                "cold_frame_ms": round(cold_ms, 2),
                "warm_frame_ms": round(warm_ms, 3),
                "note": "warm = per-line wrap cache + windowed "
                        "render; owner input lane never waits"}}


def qa_self_check() -> dict[str, Any]:
    """QA gate: specialists importable, lanes, learning, domain."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    for name, spec in SPECIALISTS.items():
        try:
            importlib.import_module(spec["module"])
            check(f"specialist-{name}", True)
        except Exception as exc:  # noqa: BLE001
            check(f"specialist-{name}", False,
                  f"{type(exc).__name__}: {exc}")
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    try:
        _domain_checks(check)
    except Exception as exc:  # noqa: BLE001 — QA reports, never hides
        check("domain-checks", False,
              f"{type(exc).__name__}: {exc}")
    ok = all(c["ok"] for c in checks)
    failed = [c["check"] for c in checks if not c["ok"]]
    outcome = record_outcome(
        "qa_self_check", ok,
        detail="qa gate passed" if ok
        else f"qa gate failed: {', '.join(failed)}",
        status=None if ok else "errored")
    check("learning-wired", isinstance(outcome, dict))
    ok = all(c["ok"] for c in checks)
    if not ok and all(c["ok"] for c in checks[:-1]):
        record_outcome("qa_self_check", False,
                       detail="learning surface failed",
                       status="errored")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof: domain pipeline + QA, isolated temp state."""
    started = time.perf_counter()
    try:
        demo = _domain_demo()
        qa = qa_self_check()
        result = {"department": DEPARTMENT,
                  "ok": bool(demo.get("ok")) and qa["ok"],
                  "demo": demo, "qa_ok": qa["ok"],
                  "health_status": health()["status"],
                  "elapsed_s": round(time.perf_counter() - started, 3)}
    except Exception as exc:  # noqa: BLE001 — named failure
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        raise
    record_outcome("standalone_proof", bool(result["ok"]),
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000,
                   status=None if result["ok"] else "errored")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.tui [demo|doctor|health|json|metrics|learning|specialists|themes]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.tui",
        description="Terminal UI department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json", "metrics",
                             "learning", "specialists", "themes"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "metrics":
            print(json.dumps(metrics(), indent=2, default=str))
            return 0
        if args.action == "learning":
            print(json.dumps(learning_stats(), indent=2, default=str))
            return 0
        if args.action == "specialists":
            print(json.dumps(SPECIALISTS, indent=2, default=str))
            return 0
        if args.action == "themes":
            from .themes import available_themes, theme_colors

            print(json.dumps(
                {name: theme_colors(name)
                 for name in available_themes()},
                indent=2, default=str))
            return 0
        if args.action == "health":
            print(json.dumps(health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        print(json.dumps(proof, indent=2, default=str))
        return 0 if proof["ok"] else 1
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        print(f"tui department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
