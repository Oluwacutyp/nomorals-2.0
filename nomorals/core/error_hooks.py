"""Global uncaught-exception safety net for the error system.

Before this module, an exception that escaped every handler vanished
into a traceback on stderr: never analysed, never journalled, never
counted — the same crash could repeat for weeks and the error system
would have no record of it. These hooks close that hole.

:func:`install_error_hooks` installs :data:`sys.excepthook` and
:func:`threading.excepthook` (plus an asyncio exception handler on a
loop when asked) that route every uncaught exception through the
Error Intelligence analysis and the incident journal, then chain to
the previous hook so tracebacks still print exactly as before.

Rules the hooks obey:

* never raise, never recurse (a hook failure is swallowed, never
  re-hooked);
* ``KeyboardInterrupt`` / ``SystemExit`` / ``GeneratorExit`` pass
  straight to the previous hook — shutting down is not an error;
* no-op until the error system is wired (:func:`record_error` is a
  no-op before :func:`set_error_system`), so importing this module
  costs nothing;
* idempotent — installing twice keeps the first hook;
* disabled with ``NM_ERROR_HOOKS=0`` / ``off`` / ``false``.

When the shared EI knowledge base already knows a fix for the
fingerprint, the hook logs it with the crash — the repeat is
answered at the moment it happens, not at the next triage.
"""

from __future__ import annotations

import os
import sys
import threading
from typing import Any

from .logging_setup import get_logger

_log = get_logger(__name__)

_installed = False
_install_lock = threading.Lock()
_prev_excepthook: Any = None
_prev_threading_hook: Any = None


def _hooks_disabled() -> bool:
    return str(os.environ.get("NM_ERROR_HOOKS", "") or "").strip().lower() in (
        "0", "off", "false", "no")


def _route(exc: BaseException, *, where: str) -> None:
    """Analyse + journal one uncaught exception. Never raises."""
    try:
        from .error_intelligence import shared_intelligence
        from .error_system import record_error

        record_error("uncaught", exc, context={"hook": where})
        try:
            analysis = shared_intelligence().analyze(
                exc, context={"hook": where})
        except Exception:  # noqa: BLE001 - analysis is best-effort here
            analysis = None
        if analysis is not None:
            learned = ""
            try:
                fix = shared_intelligence().suggest_fix(analysis.fingerprint)
                if fix is not None and fix.fix:
                    learned = f" — learned fix: {fix.fix}"
            except Exception:  # noqa: BLE001 - KB consult is best-effort
                pass
            _log.warning(
                "uncaught %s [%s] %s%s",
                where, analysis.fingerprint[:16],
                analysis.explanation, learned)
    except Exception:  # noqa: BLE001 - the hook must never raise
        pass


def _excepthook(exc_type: type[BaseException], exc: BaseException,
                tb: Any) -> None:
    """sys.excepthook replacement: record, then print as before."""
    if isinstance(exc, BaseException) and not isinstance(
            exc, (KeyboardInterrupt, SystemExit, GeneratorExit)):
        try:
            _route(exc, where="excepthook")
        except Exception:  # noqa: BLE001 - routing never blocks printing
            pass
    prev = _prev_excepthook or sys.__excepthook__
    try:
        prev(exc_type, exc, tb)
    except Exception:  # noqa: BLE001 - printing must not raise either
        pass


def _threading_excepthook(args: Any) -> None:
    """threading.excepthook replacement: record, then print as before."""
    try:
        exc = getattr(args, "exc_value", None)
        if isinstance(exc, BaseException) and not isinstance(
                exc, (KeyboardInterrupt, SystemExit, GeneratorExit)):
            _route(exc, where=f"thread:{getattr(args, 'thread', None) or '?'}")
    except Exception:  # noqa: BLE001 - passthrough + hook failures
        pass
    prev = _prev_threading_hook or threading.__excepthook__
    try:
        prev(args)
    except Exception:  # noqa: BLE001 - printing must not raise either
        pass


def install_error_hooks() -> bool:
    """Install the global hooks. Returns True when installed (or already
    installed); False when disabled by env. Never raises."""
    global _installed, _prev_excepthook, _prev_threading_hook
    if _hooks_disabled():
        return False
    with _install_lock:
        if _installed:
            return True
        try:
            _prev_excepthook = sys.excepthook
            sys.excepthook = _excepthook
            _prev_threading_hook = threading.excepthook
            threading.excepthook = _threading_excepthook
            _installed = True
            _log.info("error hooks installed (uncaught → EI + journal)")
            return True
        except Exception as exc:  # noqa: BLE001 - hooks are best-effort
            _log.warning("error hooks not installed: %s", exc)
            return False


def install_asyncio_error_handler(loop: Any) -> bool:
    """Route a loop's unhandled exceptions through the same journal.

    ``loop`` is an asyncio event loop (duck-typed: needs only
    ``set_exception_handler``). Never raises; False when disabled or
    the loop cannot take a handler.
    """
    if _hooks_disabled() or loop is None:
        return False
    try:
        def _handler(loop_arg: Any, context: dict[str, Any]) -> None:
            try:
                exc = context.get("exception")
                if isinstance(exc, BaseException):
                    _route(exc, where="asyncio")
                else:
                    _log.warning("asyncio unhandled: %s",
                                 context.get("message", context))
            except Exception:  # noqa: BLE001 - handler never raises
                pass

        loop.set_exception_handler(_handler)
        return True
    except Exception as exc:  # noqa: BLE001 - handler install is best-effort
        _log.warning("asyncio error handler not installed: %s", exc)
        return False
