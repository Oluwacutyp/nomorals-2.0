"""Process isolation for forcible termination.

Thread timeouts are cooperative only: ``Future.cancel()`` is a no-op
once the callable is running, so a hung tool leaves an UNKNOWN
outcome. Where forcible termination is appropriate (isolated
processes for dangerous / long-running tools), run the callable in
a CHILD PROCESS and ``SIGKILL`` its process group on timeout — a dead
process tree has a KNOWN outcome (dead), never unknown. The child
starts a new session at fork so the group kill also reaches any
subprocesses the callable spawned.

Mechanism: ``os.fork()`` + a result pipe. Fork inherits memory, so
the callable may be a bound method or closure — nothing is pickled
except the RESULT (written back through the pipe). The parent waits
with a deadline; on expiry it ``SIGKILL``\\ s the child and reaps it.
Child mutations never leak into the parent (separate address space).

POSIX-only (fork). On platforms without fork the call reports
``not-supported`` and the caller falls back to the cooperative
thread path. Never raises.
"""
from __future__ import annotations

import os
import pickle
import signal
from dataclasses import dataclass
from typing import Any, Callable

from .clock import Clock, SystemClock
from .failures import record_failure
from .limits import register_cap

__all__ = ["IsolatedResult", "MAX_PIPE_BYTES", "run_isolated", "fork_supported"]


def fork_supported() -> bool:
    return hasattr(os, "fork") and hasattr(os, "kill")


@dataclass
class IsolatedResult:
    """Outcome of :func:`run_isolated`.

    ``status``: ``"ok"`` (value holds the return), ``"error"``
    (the callable raised — ``error`` holds the repr), ``"crashed"``
    (child died abnormally — ``error`` holds the exit signal/code),
    ``"timeout-killed"`` (child was SIGKILLed at the deadline),
    ``"not-supported"`` (no fork on this platform).
    """

    status: str
    value: Any = None
    error: str = ""
    elapsed_s: float = 0.0


#: Default cap on the pickled result payload read back through the pipe
#: (M-13). 0 means unlimited (the default): no hard cap is imposed, and
#: a caller may opt in to a finite cap per call via
#: ``run_isolated(..., max_pipe_bytes=...)``.
#: ``NM_CORE_PROCESS_ISOLATION_MAX_PIPE_BYTES``; 0 = unlimited
#: (the default): no hard cap is imposed.
MAX_PIPE_BYTES = register_cap(
    "NM_CORE_PROCESS_ISOLATION_MAX_PIPE_BYTES", 0, area="core",
    what="most bytes read back through the isolated-call result pipe")


def run_isolated(fn: Callable[..., Any], *args: Any,
                 timeout_s: float = 60.0,
                 max_pipe_bytes: int = MAX_PIPE_BYTES,
                 clock: Clock | None = None,
                 **kwargs: Any) -> IsolatedResult:
    """Run ``fn(*args, **kwargs)`` in a forked child process.

    The child writes its pickled ``(ok, payload)`` through a pipe and
    ``os._exit``\\ s. The parent reads with a deadline: on timeout the
    child is SIGKILLed and reaped (``timeout-killed``); a child that
    dies on its own reports ``crashed`` with its exit status. An
    unpicklable result is reported as ``error`` (the child already
    exited cleanly — the CALL completed, only the return trip failed).
    The result pipe is capped at ``max_pipe_bytes`` only when a caller
    opts in to a finite value (default :data:`MAX_PIPE_BYTES` is 0,
    unlimited): exceeding a finite cap kills the child and reports
    ``error`` (not ``timeout-killed``). ``clock`` injects the time source
    (:mod:`nomorals.core.clock`).
    """
    _clock = clock if clock is not None else SystemClock()
    started = _clock.monotonic()
    if not fork_supported():
        return IsolatedResult(status="not-supported",
                              error="os.fork unavailable on this platform",
                              elapsed_s=0.0)
    read_fd, write_fd = os.pipe()
    pid = os.fork()
    if pid == 0:
        # ── child ──────────────────────────────────────────────
        try:
            # Own session/process group, so the parent's timeout kill
            # reaches the WHOLE tree the callable spawns — killing
            # only the child would leave grandchildren running (and
            # producing side effects) after a "known dead" verdict.
            try:
                os.setsid()
            except OSError as _exc:
                record_failure("process_isolation.run_isolated#2", _exc)
            os.close(read_fd)
            try:
                result = fn(*args, **kwargs)
                payload = pickle.dumps((True, result))
            except Exception as exc:  # noqa: BLE001 - report the raise
                try:
                    payload = pickle.dumps((False, repr(exc)))
                except Exception:  # noqa: BLE001 - unpicklable repr?!
                    payload = pickle.dumps((False, "call raised"))
            try:
                os.write(write_fd, payload)
            except OSError:  # noqa: BLE001 - parent gone; nothing to do
                pass
            os.close(write_fd)
        finally:
            # Never return into the parent's code: _exit skips atexit
            # handlers and stdio flushes that could double-run.
            os._exit(0)
    # ── parent ─────────────────────────────────────────────────
    os.close(write_fd)
    deadline = started + max(0.05, float(timeout_s))
    chunks: list[bytes] = []
    total_bytes = 0
    payload_too_large = False
    killed = False
    wait_status: int | None = None
    try:
        while True:
            remaining = deadline - _clock.monotonic()
            if remaining <= 0:
                # Deadline: SIGKILL the child's whole process group
                # (it did setsid at fork) + reap. The outcome is
                # KNOWN (dead), never unknown — for the tree, not
                # just the direct child. If the group is already
                # gone, fall back to the bare pid kill.
                try:
                    os.killpg(pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError, OSError):
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError as _exc:
                        record_failure("process_isolation.run_isolated", _exc)
                killed = True
                break
            import select

            r, _, _ = select.select([read_fd], [], [], min(remaining, 0.2))
            if not r:
                # No data yet: is the child already dead?
                done_pid, reaped = os.waitpid(pid, os.WNOHANG)
                if done_pid == pid:
                    wait_status = reaped
                    break
                continue
            try:
                chunk = os.read(read_fd, 65536)
            except OSError as _exc:
                record_failure("process_isolation.run_isolated#read", _exc)
                chunk = b""
            if not chunk:
                break
            total_bytes += len(chunk)
            if max_pipe_bytes and total_bytes > max_pipe_bytes:
                # M-13 cap: stop accumulating, kill the child, report
                # the cap distinctly (not as a timeout).
                payload_too_large = True
                try:
                    os.killpg(pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError, OSError):
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError as _exc:
                        record_failure("process_isolation.run_isolated#cap", _exc)
                killed = True
                break
            chunks.append(chunk)
            # The child wrote its whole payload then exited; keep
            # draining until EOF so a large result is not truncated.
    finally:
        os.close(read_fd)
        # Always reap (including the killed child) — never a zombie.
        if wait_status is None:
            try:
                _, wait_status = os.waitpid(pid, 0)
            except ChildProcessError:
                wait_status = 0
    elapsed = _clock.monotonic() - started
    if payload_too_large:
        record_failure(
            "process_isolation.pipe_cap",
            RuntimeError(
                f"result pipe exceeded {max_pipe_bytes} bytes "
                f"({total_bytes} bytes read)"))
        return IsolatedResult(status="error",
                              error=f"result pipe exceeded "
                                    f"{max_pipe_bytes} byte cap "
                                    f"({total_bytes} bytes read)",
                              elapsed_s=elapsed)
    if killed:
        return IsolatedResult(status="timeout-killed",
                              error=f"process killed after {timeout_s}s "
                                    f"timeout",
                              elapsed_s=elapsed)
    if chunks:
        try:
            ok, payload = pickle.loads(b"".join(chunks))
        except Exception as exc:  # noqa: BLE001 - corrupt result pipe
            record_failure("process_isolation.run_isolated#pipe", exc)
            return IsolatedResult(status="crashed",
                                  error=f"result pipe unreadable: {exc}",
                                  elapsed_s=elapsed)
        if ok:
            return IsolatedResult(status="ok", value=payload,
                                  elapsed_s=elapsed)
        return IsolatedResult(status="error", error=str(payload),
                              elapsed_s=elapsed)
    # No payload: the child died without reporting.
    if os.WIFEXITED(wait_status):
        code = os.WEXITSTATUS(wait_status)
        if code == 0:
            return IsolatedResult(status="error",
                                  error="child exited without a result",
                                  elapsed_s=elapsed)
        return IsolatedResult(status="crashed",
                              error=f"child exited with code {code}",
                              elapsed_s=elapsed)
    if os.WIFSIGNALED(wait_status):
        return IsolatedResult(status="crashed",
                              error=f"child killed by signal "
                                    f"{os.WTERMSIG(wait_status)}",
                              elapsed_s=elapsed)
    return IsolatedResult(status="crashed",
                          error="child died without a result",
                          elapsed_s=elapsed)
