"""Console entry point: ``python -m nomorals``.

Thin by design — the CLI corporation lives in
:mod:`nomorals.cmdline` behind the lazy :mod:`nomorals.cli`
façade, and this module imports nothing beyond the stdlib until
dispatch, so ``python -m nomorals --help`` boots at façade speed.

Entry contract (wave 13, completed wave 14):

* ``main(argv=None)`` — explicit argv for embedders/tests,
  ``sys.argv[1:]`` by default; returns the CLI's exit code.
  ``SystemExit`` from argparse (``--help``/usage errors) is
  recorded with a true label (exit 0 success, non-zero failure)
  and then propagates untouched: it is the CLI speaking, not a
  failure to reinterpret.  Non-string argv is a named failure.
* ``--version`` / ``-V`` as the exact sole argument answer from
  the single version source (:mod:`nomorals.version`) without
  importing the CLI estate — measured 2026-12-22, the delegated
  path cost ~0.6 s over a bare interpreter on a loaded box, the
  fast path costs what ``import nomorals`` costs.  Any other
  argv shape delegates unchanged.  Owner override:
  ``NM_MAIN_ENTRY_FASTPATH=0`` disables the fast path and
  delegates even the exact token.  (The ``nm`` console script
  enters via ``nomorals.cli:main`` and does not pass through
  here; its ``--version`` is the parser's, same version source.)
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
    "interrupts": 0, "broken_pipes": 0, "system_exits": 0,
    "version_fastpaths": 0, "qa_runs": 0,
    "qa_failures": 0, "last_exit_code": None,
    "last_dispatch_ms": None, "last_error": "",
}

#: Exact sole-argument tokens answered from the version source.
_VERSION_TOKENS = frozenset({"--version", "-V"})


def _env_flag(name: str) -> bool:
    """One env-flag grammar everywhere: 1/true/yes/on is on."""
    return os.environ.get(name, "").strip().lower() in (
        "1", "true", "yes", "on")


def _env_disabled(name: str) -> bool:
    """Owner off-switch grammar: 0/false/no/off is off."""
    return os.environ.get(name, "").strip().lower() in (
        "0", "false", "no", "off")


def _is_version_fastpath(args: list[str]) -> bool:
    """True only for the exact sole version token, owner permitting."""
    return len(args) == 1 and args[0] in _VERSION_TOKENS \
        and not _env_disabled("NM_MAIN_ENTRY_FASTPATH")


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
    current = metrics()
    report: dict[str, Any] = {
        "department": DEPARTMENT, "schema": SCHEMA,
        # Honest: a failed QA verdict is not "ok"; dispatch
        # failures are commands failing, not the door breaking.
        "ok": current["qa_failures"] == 0, "metrics": current,
        "standalone": "python -m nomorals --help",
        "version_fastpath_env": "NM_MAIN_ENTRY_FASTPATH",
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
              args: list[str], *, quiet: bool = False) -> int:
    """Run one dispatch under the exit-code contract (testable).

    ``SystemExit`` and (under ``NM_TRACEBACK``) unexpected errors
    are recorded first, then re-raised untouched — recording must
    never swallow the CLI speaking, and speaking must never skip
    the record.  ``quiet`` is for QA: verdicts, not stderr noise.
    """
    started = time.perf_counter()
    verdict = "success"
    error = ""
    code = 0
    pending: BaseException | None = None
    try:
        code = cli_main(args)
        if code is None:
            code = 0
        if isinstance(code, bool) or not isinstance(code, int):
            raise TypeError(
                f"CLI returned non-integer exit code {code!r}")
        if code != 0:
            verdict = "errored"
            error = f"exit code {code}"
    except KeyboardInterrupt:
        if not quiet:
            print("nomorals: interrupted", file=sys.stderr)
        code, verdict = 130, "interrupted"
    except BrokenPipeError:
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except Exception:  # noqa: BLE001 - shutdown hygiene only
            pass
        code, verdict = 0, "broken_pipe"
    except SystemExit as exc:
        # argparse --help/--version (0) and usage errors (2): the
        # CLI speaking.  Label truly, record, re-raise untouched.
        raw = exc.code
        code = raw if isinstance(raw, int) and not isinstance(
            raw, bool) else (0 if raw is None else 1)
        if code == 0:
            verdict = "success"
        else:
            verdict = "errored"
            error = f"SystemExit({raw!r})"
        pending = exc
    except Exception as exc:  # noqa: BLE001 - named, never hidden
        code, verdict = 1, "errored"
        error = f"{type(exc).__name__}: {exc}"
        if _env_flag("NM_TRACEBACK"):
            pending = exc
        elif not quiet:
            print(f"nomorals: {error}", file=sys.stderr)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    with _LOCK:
        _METRICS["dispatches"] += 1
        key = {"success": "successes", "interrupted": "interrupts",
               "broken_pipe": "broken_pipes"}.get(verdict, "failures")
        _METRICS[key] += 1
        if pending is not None and isinstance(pending, SystemExit):
            _METRICS["system_exits"] += 1
        _METRICS["last_exit_code"] = code
        _METRICS["last_dispatch_ms"] = round(elapsed_ms, 3)
        # last_error describes the LAST dispatch, not history:
        # a clean dispatch clears a stale failure.
        _METRICS["last_error"] = error[:500] if error else ""
    # True labels: only a clean dispatch is success; interrupt and
    # broken pipe are their own slices, never dressed as success.
    _record_outcome(
        "dispatch", verdict == "success",
        detail=error or f"argv={args[:3]} exit={code}",
        latency_ms=elapsed_ms,
        status=None if verdict == "success" else verdict)
    if _env_flag("NM_BOOT_TIMING") and not quiet:
        print(f"nomorals: dispatch {elapsed_ms:.1f}ms",
              file=sys.stderr)
    if pending is not None:
        raise pending
    return code


def _version_fastpath(args: list[str]) -> int:
    """Answer ``--version``/``-V`` from the single version source.

    ``nomorals.version`` is already resident (the package front
    door imports it); the CLI estate is never imported.  Runs
    under the same dispatch contract, so metrics, learning,
    broken-pipe and boot-timing behave identically.
    """
    def answer(argv: list[str]) -> int:
        from .version import format_version

        print(format_version())
        return 0

    with _LOCK:
        _METRICS["version_fastpaths"] += 1
    return _dispatch(answer, args)


def main(argv: Sequence[str] | None = None) -> int:
    """``python -m nomorals`` entry: dispatch through the façade."""
    args = list(sys.argv[1:] if argv is None else argv)
    if any(not isinstance(arg, str) for arg in args):
        bad = next(arg for arg in args if not isinstance(arg, str))
        print(f"nomorals: TypeError: argv entries must be str, "
              f"got {type(bad).__name__}: {bad!r}", file=sys.stderr)
        _record_outcome("dispatch", False,
                        detail=f"non-str argv {bad!r}",
                        status="errored")
        return 1
    if _is_version_fastpath(args):
        return _version_fastpath(args)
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

    Injected dispatchers exercise success, interrupt, failure,
    non-integer recovery, SystemExit record-and-reraise and the
    version fast-path gate.  Records the true verdict.
    """
    checks: dict[str, bool] = {}
    saved = os.environ.pop("NM_TRACEBACK", None)
    saved_fastpath = os.environ.pop("NM_MAIN_ENTRY_FASTPATH", None)
    try:
        checks["success_code"] = \
            _dispatch(lambda a: 7, [], quiet=True) == 7
        checks["none_is_zero"] = \
            _dispatch(lambda a: None, [], quiet=True) == 0

        def interrupt(argv: list[str]) -> int:
            raise KeyboardInterrupt

        checks["interrupt_130"] = \
            _dispatch(interrupt, [], quiet=True) == 130

        def boom(argv: list[str]) -> int:
            raise RuntimeError("qa boom")

        checks["failure_named_exit_1"] = \
            _dispatch(boom, [], quiet=True) == 1
        checks["non_int_recovered"] = \
            _dispatch(lambda a: "seven", [], quiet=True) == 1
        checks["bool_recovered"] = \
            _dispatch(lambda a: True, [], quiet=True) == 1
        checks["last_error_cleared"] = \
            _dispatch(lambda a: 0, [], quiet=True) == 0 \
            and metrics()["last_error"] == ""

        def usage_exit(argv: list[str]) -> int:
            raise SystemExit(2)

        before = metrics()["system_exits"]
        try:
            _dispatch(usage_exit, [], quiet=True)
            checks["system_exit_reraised"] = False
        except SystemExit as exc:
            checks["system_exit_reraised"] = exc.code == 2 \
                and metrics()["system_exits"] == before + 1 \
                and metrics()["last_exit_code"] == 2
        checks["version_fastpath"] = \
            _is_version_fastpath(["--version"]) \
            and _is_version_fastpath(["-V"]) \
            and not _is_version_fastpath(["--version", "extra"]) \
            and not _is_version_fastpath(["status"])
        os.environ["NM_MAIN_ENTRY_FASTPATH"] = "0"
        checks["version_fastpath_owner_override"] = \
            not _is_version_fastpath(["--version"])
        del os.environ["NM_MAIN_ENTRY_FASTPATH"]
    finally:
        if saved is not None:
            os.environ["NM_TRACEBACK"] = saved
        if saved_fastpath is not None:
            os.environ["NM_MAIN_ENTRY_FASTPATH"] = saved_fastpath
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
