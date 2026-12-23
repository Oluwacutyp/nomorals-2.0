"""Console entry point: ``python -m nomorals``.

Thin by design — the CLI corporation lives in
:mod:`nomorals.cmdline` behind the lazy :mod:`nomorals.cli`
façade, and this module imports nothing beyond the stdlib until
dispatch, so ``python -m nomorals --help`` boots at façade speed.

Entry contract (wave 13, completed wave 14):

* ``main(argv=None)`` — explicit argv for embedders/tests,
  ``sys.argv[1:]`` by default; returns the CLI's exit code.
  ``SystemExit`` from argparse (``--help``) propagates untouched:
  it is the CLI speaking, not a failure to reinterpret.
* ``KeyboardInterrupt`` → exit 130 (128+SIGINT), no traceback:
  Ctrl-C is the owner speaking, not a crash.
* ``BrokenPipeError`` (``nm … | head``) → exit 0 with stdout
  redirected to devnull so interpreter shutdown stays quiet.
* Any other failure → one-line ``nomorals: <error>`` on stderr
  and exit 1; ``NM_TRACEBACK=1`` (owner override) re-raises the
  full traceback for debugging.  Nothing is swallowed silently:
  the error is always named.  A non-integer return from the CLI
  is a named failure too, never a bare ``int()`` traceback.
* ``NM_BOOT_TIMING=1`` prints dispatch wall-time to stderr —
  measured boot evidence on demand, zero cost when off.  Timing
  is always measured into :func:`metrics` either way.
* Corporation shape without boot bloat: :func:`metrics`,
  :func:`health` and :func:`qa_self_check` (standalone proof of
  the exit-code contract against injected dispatchers — the real
  CLI is never imported by QA), and dispatch outcomes record
  into department learning under ``main-entry`` with true labels
  (success vs errored/interrupted; ``NM_MAIN_ENTRY_LEARNING=0``
  disables) — resident-only, so the front door never imports the
  learning stack just to open.  Docs: ``docs/ROOT_ENTRY.md``.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from typing import Any, Callable, Sequence

__all__ = ["DEPARTMENT", "SCHEMA", "health", "main", "metrics",
           "qa_self_check"]

DEPARTMENT = "main-entry"
SCHEMA = "nomorals.main-entry/v2"

_LOCK = threading.Lock()
_METRICS: dict[str, Any] = {
    "dispatches": 0, "successes": 0, "failures": 0,
    "interrupts": 0, "broken_pipes": 0, "qa_runs": 0,
    "qa_failures": 0, "last_exit_code": None,
    "last_dispatch_ms": None, "last_error": "",
}


def _env_flag(name: str) -> bool:
    """One env-flag grammar everywhere: 1/true/yes/on is on."""
    return os.environ.get(name, "").strip().lower() in (
        "1", "true", "yes", "on")


def _record_outcome(action: str, success: bool, *,
                    detail: str = "",
                    latency_ms: float | None = None,
                    status: str | None = None) -> None:
    """Department learning, true labels, resident-only, fail-open."""
    if os.environ.get("NM_MAIN_ENTRY_LEARNING", "").strip() == "0":
        return
    try:
        learning = sys.modules.get(
            "nomorals.core.department_learning")
        if learning is None:
            return  # never import the stack just to open the door
        learning.record_outcome(
            DEPARTMENT, action, bool(success), detail=detail,
            latency_ms=latency_ms, status=status)
    except Exception:  # noqa: BLE001 - fail-open by design
        pass


def metrics() -> dict[str, Any]:
    """Dispatch metrics: counts by verdict, last code/timing."""
    with _LOCK:
        return {**_METRICS, "department": DEPARTMENT,
                "schema": SCHEMA}


def health() -> dict[str, Any]:
    """Department health: metrics + learning consumption if resident."""
    report: dict[str, Any] = {
        "department": DEPARTMENT, "schema": SCHEMA,
        "ok": True, "metrics": metrics(),
        "standalone": "python -m nomorals --help",
    }
    learning: dict[str, Any] = {"department": DEPARTMENT,
                                "resident": False}
    module = sys.modules.get("nomorals.core.department_learning")
    if module is not None:
        learning["resident"] = True
        try:
            learning["stats"] = module.department_learning_stats(
                DEPARTMENT)
            learning["evolution_targets"] = \
                module.evolution_targets(5)
        except Exception as exc:  # noqa: BLE001 - honest absence
            learning["error"] = f"{type(exc).__name__}: {exc}"
    report["learning"] = learning
    return report


def _dispatch(cli_main: Callable[[list[str]], Any],
              args: list[str]) -> int:
    """Run one dispatch under the exit-code contract (testable)."""
    started = time.perf_counter()
    verdict = "success"
    error = ""
    try:
        code = cli_main(args)
        if code is None:
            code = 0
        if isinstance(code, bool) or not isinstance(code, int):
            raise TypeError(
                f"CLI returned non-integer exit code {code!r}")
    except KeyboardInterrupt:
        print("nomorals: interrupted", file=sys.stderr)
        code, verdict = 130, "interrupted"
    except BrokenPipeError:
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except Exception:  # noqa: BLE001 - shutdown hygiene only
            pass
        code, verdict = 0, "broken_pipe"
    except Exception as exc:  # noqa: BLE001 - named, never hidden
        if _env_flag("NM_TRACEBACK"):
            raise
        print(f"nomorals: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        code, verdict = 1, "errored"
        error = f"{type(exc).__name__}: {exc}"
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    with _LOCK:
        _METRICS["dispatches"] += 1
        key = {"success": "successes", "interrupted": "interrupts",
               "broken_pipe": "broken_pipes"}.get(verdict, "failures")
        _METRICS[key] += 1
        _METRICS["last_exit_code"] = code
        _METRICS["last_dispatch_ms"] = round(elapsed_ms, 3)
        if error:
            _METRICS["last_error"] = error[:500]
    # True labels: only a clean dispatch is success; interrupt and
    # broken pipe are their own slices, never dressed as success.
    _record_outcome(
        "dispatch", verdict == "success",
        detail=error or f"argv={args[:3]} exit={code}",
        latency_ms=elapsed_ms,
        status=None if verdict == "success" else verdict)
    if _env_flag("NM_BOOT_TIMING"):
        print(f"nomorals: dispatch {elapsed_ms:.1f}ms",
              file=sys.stderr)
    return code


def main(argv: Sequence[str] | None = None) -> int:
    """``python -m nomorals`` entry: dispatch through the façade."""
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        from .cli import main as _cli_main
    except Exception as exc:  # noqa: BLE001 - named, never hidden
        if _env_flag("NM_TRACEBACK"):
            raise
        print(f"nomorals: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        _record_outcome("dispatch", False, detail=str(exc),
                        status="errored")
        return 1
    return _dispatch(_cli_main, args)


def qa_self_check() -> dict[str, Any]:
    """Standalone proof of the exit-code contract; CLI unimported.

    Injected dispatchers exercise success, interrupt, failure and
    non-integer recovery.  Records the true verdict.
    """
    checks: dict[str, bool] = {}
    saved = os.environ.pop("NM_TRACEBACK", None)
    try:
        checks["success_code"] = _dispatch(lambda a: 7, []) == 7
        checks["none_is_zero"] = _dispatch(lambda a: None, []) == 0

        def interrupt(argv: list[str]) -> int:
            raise KeyboardInterrupt

        checks["interrupt_130"] = _dispatch(interrupt, []) == 130

        def boom(argv: list[str]) -> int:
            raise RuntimeError("qa boom")

        checks["failure_named_exit_1"] = _dispatch(boom, []) == 1
        checks["non_int_recovered"] = \
            _dispatch(lambda a: "seven", []) == 1
        checks["bool_recovered"] = \
            _dispatch(lambda a: True, []) == 1
    finally:
        if saved is not None:
            os.environ["NM_TRACEBACK"] = saved
    ok = all(checks.values())
    with _LOCK:
        _METRICS["qa_runs"] += 1
        _METRICS["qa_failures"] += 0 if ok else 1
    _record_outcome("qa_self_check", ok, detail=str(checks),
                    status=None if ok else "errored")
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": ok,
            "checks": checks, "metrics": metrics(),
            "standalone": "python -m nomorals --help"}


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
